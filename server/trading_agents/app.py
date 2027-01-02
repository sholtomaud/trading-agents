"""The FastAPI app: read-only REST endpoints and the /ws stream (docs/schema-v0.md)."""
from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import os
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, Response

from . import __version__, contract
from . import floor as F
from . import livefeed as LV
from . import ticker as TK
from . import trials as T
from .config import Settings
from .models import (AssistantReply, AssistantRequest, CapitalFlow, CapitalFlowIn, FundStart, FundStartIn, Overnight, Owner, AssistantStatus, ToolSpec, Directive, DirectiveIn, DirectiveState, GlossaryEntry, Headline, RunwayHistory, SettingGroup, SettingsIn, SettingsState, Treasury,
                     Alert, Candidate, Event, FloorDetail, FloorName, FloorRisk, FloorRiskCalls, FloorSnapshot, FloorSummary, Fund, LabAgentDetail,
                     LabAgentPage, LabCandidateDetail, LabCandidatePage, LabGraduate, LabRooms, Leaderboard, MarketsMessage, PoolStats, RiskLimits, Status, Strategy,
                     SimBatchDetail, SimPlanIn, SimReplay, Simulations, StrategyStatus, Studies, StudyAgent, StudyDetail, StudyPay, StudyPlanIn, Desk, DeskDetail, DeskStrategy, Ticker, Trade, Trader, Trial, TrialSummary, TuningState)
from .source import TrialSource
from .stream import Hub, utcnow

EVENTS_IN_SNAPSHOT = 50


@dataclass
class Context:
    """Everything a request handler or background task needs."""
    settings: Settings
    source: TrialSource
    hub: Hub
    started_at: dt.datetime = field(default_factory=utcnow)
    feed: Literal['ok', 'lagging', 'down'] = 'ok'
    next_refresh_at: dt.datetime | None = None
    floor: Any = None  # floor.Floor, set by create_app
    pool: Any = None   # lab.jobs.AdaptivePool when [compute] enabled = true (set by __main__.build)
    lab: Any = None    # lab.rooms.Lab when [lab] enabled = true (set by __main__.build)
    fund: Any = None   # the strategy pool, traders, floors and fund (docs/rooms-plan.md, "Strategy pool")
    ticker: Any = None # the header ticker's latest prices
    desk: Any = None   # live.desk.Desk when [desk] is on (set by __main__.build): strategies trading live
    live: Any = None   # livefeed.LiveService: /ws/live, set by create_app
    markets: Any = None  # markets.service.MarketService: the market leaderboards, set by create_app
    ceo: Any = None    # treasury, runway, headline, alerts, directives (docs/ceo-plan.md)
    sims: Any = None   # sims.service.SimService when [sims] is on (set by __main__.build)
    form: Any = None   # settings_form.SettingsForm: the settings the owner changes in the app
    assistant: Any = None  # the assistant panel's server side (docs/ceo-plan.md, work package 23)

    def status(self) -> Status:
        return Status(version=__version__, started_at=self.started_at, data_as_of=self.source.data_as_of(),
                      feed=self.feed, next_refresh_at=self.next_refresh_at)

    def trials(self) -> list[Trial]:
        return [t for t in (self.source.trial(i) for i in self.source.trial_ids()) if t is not None]

    def set_feed(self, state: Literal['ok', 'lagging', 'down']) -> None:
        if state != self.feed:
            self.feed = state
            self.hub.publish('status', self.status())

    def publish_refresh(self, result: Any) -> None:
        """Broadcast what a refresh changed (Refresher.on_result), then a status for its data_as_of.

        Events go out under the seqs apply() reserved for them, before anything else takes one.
        Call on the event loop straight after apply, with no await in between.
        """
        if not result.changed:
            return
        for type_, data in result.messages():
            self.hub.publish(type_, data, seq=data.seq if type_ == 'event' else None)
        self.hub.publish('status', self.status())


Background = Callable[[Context], Awaitable[None]]


def create_app(settings: Settings, source: TrialSource, hub: Hub | None = None,
               background: tuple[Background, ...] = ()) -> FastAPI:
    """Build the app. `background` tasks run for the app's lifetime (scheduler, price feed)."""
    if hub is None:
        hub = Hub(start_seq=max((e.seq for e in source.events()), default=0))
    ctx = Context(settings=settings, source=source, hub=hub)
    limits = RiskLimits(max_gross_leverage=settings.max_gross_leverage, max_trial_drawdown=settings.max_trial_drawdown,
                        max_floor_drawdown=settings.max_floor_drawdown)
    ctx.floor = F.Floor(source, hub, limits, feed_kind=settings.feed, feed_state=lambda: ctx.feed)
    hub.listeners.append(ctx.floor.on_publish)
    ctx.ticker = TK.Ticker(list(settings.ticker_symbols) + TK.trial_symbols(source))
    hub.listeners.append(ctx.ticker.on_publish)
    ctx.live = LV.LiveService(ctx, feed_kind=settings.feed)
    ctx.ticker.listeners.append(ctx.live.on_tick)
    hub.listeners.append(ctx.live.on_publish)
    from .markets.service import MarketService
    ctx.markets = MarketService(ctx)
    from .pool import FundService
    ctx.fund = FundService(ctx)
    from .ceo.service import CeoService
    ctx.ceo = CeoService(ctx)
    from .settings_form import SettingsForm
    ctx.form = SettingsForm(ctx)   # lays what the settings forms saved over the .ini: ctx.settings from here on
    if ctx.form.changed:
        ctx.ceo.apply_limits()
    from .assistant.service import AssistantService
    ctx.assistant = AssistantService(ctx)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        tasks = [asyncio.create_task(hub.heartbeat_loop(settings.heartbeat_seconds))]
        tasks += [asyncio.create_task(job(ctx)) for job in background]
        try:
            yield
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title=contract.TITLE, version=__version__, lifespan=lifespan,
                  description='Paper-trading agents: frozen candidates replayed on public Binance data. '
                              'Read-only in v0. The /ws stream is described in /asyncapi.json; its message '
                              'models are also listed in the components below.')
    app.state.ctx = ctx
    app.state.background = background

    def need(tid: str) -> Trial:
        t = source.trial(tid)
        if t is None:
            raise HTTPException(404, f'no trial {tid!r}')
        return t

    @app.get('/api/health', response_model=Status, tags=['status'])
    def health() -> Status:
        return ctx.status()

    @app.get('/api/trials', response_model=list[TrialSummary], tags=['trials'])
    def list_trials() -> list[TrialSummary]:
        return [T.summary(t) for t in ctx.trials()]

    @app.get('/api/trials/{trial_id}', response_model=Trial, tags=['trials'])
    def get_trial(trial_id: str) -> Trial:
        return need(trial_id)

    @app.get('/api/trials/{trial_id}/run', tags=['trials'],
             responses={200: {'description': 'The velez-run/v1 document, byte for byte what the engine wrote',
                              'content': {'application/json': {'schema': {'type': 'object'}}}}})
    def get_run(trial_id: str) -> Response:
        need(trial_id)
        raw = source.run_bytes(trial_id)
        if raw is None:
            raise HTTPException(404, f'{trial_id} has no complete day yet')
        return Response(raw, media_type='application/json')

    @app.get('/api/trials/{trial_id}/trades', response_model=list[Trade], tags=['trials'])
    def get_trades(trial_id: str, state: Literal['open', 'closed'] | None = None) -> list[Trade]:
        need(trial_id)
        ts = source.trades(trial_id)
        if state == 'open':
            ts = [t for t in ts if t.exit_time is None]
        elif state == 'closed':
            ts = [t for t in ts if t.exit_time is not None]
        return ts

    @app.get('/api/events', response_model=list[Event], tags=['events'])
    def get_events(limit: int = Query(50, ge=1, le=1000), before_seq: int | None = None) -> list[Event]:
        evs = [e for e in source.events() if before_seq is None or e.seq < before_seq]
        return sorted(evs, key=lambda e: e.seq, reverse=True)[:limit]

    @app.get('/api/candidates', response_model=list[Candidate], tags=['trials'])
    def get_candidates() -> list[Candidate]:
        return source.candidates()

    @app.get('/api/floor', response_model=FloorSnapshot, tags=['floor'])
    def get_floor() -> FloorSnapshot:
        """The trading floor: each agent's state, intraday exposure from live prices (an estimate; official
        marks stay daily), the cash ledger and the advisory risk manager's limits and breaches."""
        return ctx.floor.snapshot()

    @app.get('/api/lab/pool', response_model=PoolStats, tags=['lab'])
    def get_pool() -> PoolStats:
        """The lab's job pool: workers, jobs per room and the headroom readings that size it."""
        if ctx.pool is None:
            return PoolStats(enabled=False)
        return PoolStats.model_validate(ctx.pool.stats())

    @app.get('/api/lab/rooms', response_model=LabRooms, tags=['lab'])
    def get_lab_rooms() -> LabRooms:
        """The lab's rooms of trainee agents: agents by state, trials, gate verdicts, graduations, jobs,
        compute share and diversity-archive coverage. Backtest numbers only (train/validation/test)."""
        if ctx.lab is None:
            return LabRooms(enabled=False)
        return LabRooms.model_validate(ctx.lab.overview())

    @app.get('/api/lab/agents', response_model=LabAgentPage, tags=['lab'])
    def get_lab_agents(room: str | None = None, state: str | None = None, family: str | None = None,
                       sort: Literal['validation', 'train', 'trials', 'generation', 'activity', 'id'] = 'validation',
                       limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> LabAgentPage:
        """Trainee agents, a page at a time. Sorting by a backtest score is a tool for finding agents,
        not a ranking: rankings use forward paper results only (the Trading floor)."""
        if ctx.lab is None:
            return LabAgentPage(total=0, offset=offset, limit=limit, counts={}, agents=[])
        return LabAgentPage.model_validate(ctx.lab.agents_page(room=room, state=state, family=family, sort=sort,
                                                               limit=limit, offset=offset))

    @app.get('/api/lab/agents/{agent_id}', response_model=LabAgentDetail, tags=['lab'])
    def get_lab_agent(agent_id: str) -> LabAgentDetail:
        """One trainee: training curve, best candidates by validation, gate verdicts, recent trials and,
        for a graduate, its frozen definition."""
        d = ctx.lab.agent_detail(agent_id) if ctx.lab is not None else None
        if d is None:
            raise HTTPException(404, f'no agent {agent_id!r}')
        return LabAgentDetail.model_validate(d)

    @app.get('/api/lab/candidates', response_model=LabCandidatePage, tags=['lab'])
    def get_lab_candidates(room: str | None = None, family: str | None = None, agent: str | None = None,
                           tested: bool | None = None, validated: bool | None = None,
                           sort: Literal['validation', 'train', 'newest', 'oldest'] = 'validation',
                           limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)) -> LabCandidatePage:
        """Every configuration the trainees scored, a page at a time, with backtest scores only. Sorting by
        a backtest score is a way to find candidates, never a rank: strategies rank on forward paper."""
        if ctx.lab is None:
            return LabCandidatePage(total=0, evaluations=0, offset=offset, limit=limit, note='The lab is off.',
                                    candidates=[])
        return LabCandidatePage.model_validate(ctx.lab.candidates_page(
            room=room, family=family, agent=agent, tested=tested, validated=validated, sort=sort, limit=limit,
            offset=offset))

    @app.get('/api/lab/candidates/{trial_id}', response_model=LabCandidateDetail, tags=['lab'])
    def get_lab_candidate(trial_id: int) -> LabCandidateDetail:
        """One candidate: its full parameters, symbols and code hash, every evaluation, its gate verdict and
        the windows and gate rules it was scored under."""
        d = ctx.lab.candidate_detail(trial_id) if ctx.lab is not None else None
        if d is None:
            raise HTTPException(404, f'no candidate {trial_id}')
        return LabCandidateDetail.model_validate(d)

    @app.get('/api/lab/graduates', response_model=list[LabGraduate], tags=['lab'])
    def get_lab_graduates() -> list[LabGraduate]:
        """Candidates that passed the gate, frozen. They join a floor as forward paper trials in floor v2."""
        if ctx.lab is None:
            return []
        return [LabGraduate.model_validate(g) for g in ctx.lab.graduates()]

    def fund_or_503() -> Any:
        if ctx.fund is None:
            raise HTTPException(503, 'the strategy pool is not running')
        return ctx.fund

    @app.get('/api/fund', response_model=Fund, tags=['fund'])
    def get_fund() -> Fund:
        """The fund overview: every floor side by side, ranked on forward paper results, with the best
        strategies across floors, the lab at a glance and the gate settings the bots are tuning."""
        return Fund.model_validate(fund_or_503().fund())

    @app.get('/api/floors', response_model=list[FloorSummary], tags=['fund'])
    def get_floors() -> list[FloorSummary]:
        return [FloorSummary.model_validate(f) for f in fund_or_503().floors()]

    @app.get('/api/floors/{floor_id}', response_model=FloorDetail, tags=['fund'])
    def get_floor_detail(floor_id: str) -> FloorDetail:
        """One floor: its traders, its strategy leaderboard and how its supervisor splits capital."""
        d = fund_or_503().floor(floor_id)
        if d is None:
            raise HTTPException(404, f'no floor {floor_id!r}')
        return FloorDetail.model_validate(d)

    @app.get('/api/floors/{floor_id}/risk', response_model=FloorRisk, tags=['fund'])
    def get_floor_risk(floor_id: str) -> FloorRisk:
        """What one floor holds at the last daily close, what that puts at risk, how it is hedged (or that it is
        not), and the limits it is watched against."""
        d = fund_or_503().floor_risk(floor_id)
        if d is None:
            raise HTTPException(404, f'no floor {floor_id!r}')
        return FloorRisk.model_validate(d)

    @app.get('/api/floors/{floor_id}/risk-calls', response_model=FloorRiskCalls, tags=['fund'])
    def get_floor_risk_calls(floor_id: str) -> FloorRiskCalls:
        """What each of the floor's traders last decided about its risk (hold, hedge or cut), and why."""
        d = fund_or_503().risk_calls(floor_id)
        if d is None:
            raise HTTPException(404, f'no floor {floor_id!r}')
        return FloorRiskCalls.model_validate(d)

    @app.get('/api/strategies', response_model=Leaderboard, tags=['fund'])
    def get_strategies(floor: FloorName | None = None, status: StrategyStatus | None = None,
                       ranked: bool | None = None, limit: int = Query(100, ge=1, le=1000),
                       offset: int = Query(0, ge=0)) -> Leaderboard:
        """The strategy leaderboard, ranked on forward paper results, a page at a time (the first page is the
        top 100). `ranked=true` keeps ranked strategies only; `ranked=false` the rest (warming up, probation,
        retired)."""
        return Leaderboard.model_validate(fund_or_503().leaderboard(floor=floor, status=status, ranked=ranked,
                                                                    limit=limit, offset=offset))

    @app.get('/api/strategies/{strategy_id}', response_model=Strategy, tags=['fund'])
    def get_strategy(strategy_id: str) -> Strategy:
        d = fund_or_503().strategy(strategy_id)
        if d is None:
            raise HTTPException(404, f'no strategy {strategy_id!r}')
        return Strategy.model_validate(d)

    @app.get('/api/desk/strategies', response_model=Desk, tags=['fund'])
    def get_desk() -> Desk:
        """The live desk: when each strategy last decided and decides next, and what it holds. Paper only; official
        marks and ranks come from the daily replay."""
        if ctx.desk is None:
            return Desk(enabled=False, live=False, strategies=[])
        return Desk(enabled=True, live=ctx.desk.live_clock, strategies=[DeskStrategy.model_validate(s) for s in ctx.desk.states()])

    @app.get('/api/desk/strategies/{strategy_id}', response_model=DeskDetail, tags=['fund'])
    def get_desk_strategy(strategy_id: str) -> DeskDetail:
        """One strategy on the live desk, with its newest recorded trades."""
        s = ctx.desk.state(strategy_id) if ctx.desk is not None else None
        if s is None:
            raise HTTPException(404, f'{strategy_id!r} is not on the desk')
        return DeskDetail.model_validate(dict(s, live=ctx.desk.live_clock, trades=ctx.desk.trades(strategy_id)))

    @app.get('/api/traders/{trader_id}', response_model=Trader, tags=['fund'])
    def get_trader(trader_id: str) -> Trader:
        d = fund_or_503().trader(trader_id)
        if d is None:
            raise HTTPException(404, f'no trader {trader_id!r}')
        return Trader.model_validate(d)

    @app.get('/api/lab/tuning', response_model=TuningState, tags=['lab'])
    def get_tuning() -> TuningState:
        """Gate settings the room managers and floor supervisors tune, within hard bounds, and their history."""
        return TuningState.model_validate(fund_or_503().tuning())

    @app.get('/api/ticker', response_model=Ticker, tags=['status'])
    def get_ticker() -> Ticker:
        """The header ticker: symbols and their latest prices from the live feed. Display only."""
        if ctx.ticker is None:
            return Ticker(feed=ctx.feed, items=[])
        return Ticker.model_validate(ctx.ticker.snapshot(ctx.feed))

    @app.get('/api/markets', response_model=MarketsMessage, tags=['status'])
    def get_markets() -> MarketsMessage:
        """The market leaderboards: gainers, losers, sectors, regions, blue chips and funds. Display only;
        /ws/markets sends the same thing as it changes."""
        return ctx.markets.message()

    def ceo_or_503() -> Any:
        if ctx.ceo is None:
            raise HTTPException(503, 'the treasury is not running')
        return ctx.ceo

    @app.get('/api/headline', response_model=Headline, tags=['ceo'])
    def get_headline() -> Headline:
        """The CEO's headline: runway, net cash flow, drawdown against its limit, return against the
        benchmark and directive compliance, with the alerts open now."""
        return Headline.model_validate(ceo_or_503().headline())

    @app.get('/api/treasury', response_model=Treasury, tags=['ceo'])
    def get_treasury() -> Treasury:
        """Costs (real) against trading income (paper), the solvency reserve and the cost ratio."""
        return Treasury.model_validate(ceo_or_503().treasury())

    @app.get('/api/runway', response_model=RunwayHistory, tags=['ceo'])
    def get_runway() -> RunwayHistory:
        """The latest Bayesian runway forecast and how earlier nightly forecasts moved."""
        return RunwayHistory.model_validate(ceo_or_503().runway())

    @app.get('/api/alerts', response_model=list[Alert], tags=['ceo'])
    def get_alerts(open_only: bool = False, limit: int = Query(100, ge=1, le=500)) -> list[Alert]:
        return [Alert.model_validate(a) for a in ceo_or_503().alerts(open_only=open_only, limit=limit)]

    @app.get('/api/owner', response_model=Owner, tags=['ceo'])
    def get_owner() -> Owner:
        """The owner's questions about the fund's money, answered now: what it started with, what it is worth,
        whether to put more in (how much, by when), whether it can pay the owner's salary, and whether it is trading."""
        return Owner.model_validate(ceo_or_503().owner())

    @app.get('/api/overnight', response_model=Overnight, tags=['ceo'])
    def get_overnight() -> Overnight:
        """Can the CEO go to sleep? One verdict, the checks behind it (where it runs, prices, strategies, the loss
        limit, money, alerts), the worst plausible night, the last 12 hours, and the fund's value against BTC and its
        fall from peak."""
        return Overnight.model_validate(ceo_or_503().overnight())

    @app.post('/api/capital', response_model=CapitalFlow, status_code=201, tags=['ceo'])
    def post_capital(body: CapitalFlowIn) -> CapitalFlow:
        """Record money the owner puts into the fund (positive) or takes out (negative), from today (UTC). It is
        fund cash outside the floors, never trading income, and it never changes a past day."""
        try:
            return CapitalFlow.model_validate(ceo_or_503().add_flow(body.usd, body.note))
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get('/api/fund/start', response_model=FundStart, tags=['ceo'])
    def get_fund_start() -> FundStart:
        """What the fund started with and when, and the funds the owner replaced by starting again."""
        return FundStart.model_validate(ceo_or_503().fund_start())

    @app.post('/api/fund/start', response_model=FundStart, tags=['ceo'])
    def post_fund_start(body: FundStartIn) -> FundStart:
        """Start the fund again with new amounts, counted from a past close. The fund it replaces is kept in
        `earlier`. Strategies keep their own forward records."""
        try:
            return FundStart.model_validate(ceo_or_503().start_again(body.directional, body.market_neutral, body.start))
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.get('/api/directives', response_model=DirectiveState, tags=['ceo'])
    def get_directives() -> DirectiveState:
        return DirectiveState.model_validate(ceo_or_503().directives())

    @app.post('/api/directives', response_model=Directive, status_code=201, tags=['ceo'])
    def post_directive(body: DirectiveIn) -> Directive:
        """Issue a directive. It applies from the next decision point and never changes past results."""
        try:
            return Directive.model_validate(ceo_or_503().issue(body))
        except ValueError as e:
            raise HTTPException(422, str(e)) from None

    @app.post('/api/directives/{directive_id}/revoke', response_model=Directive, tags=['ceo'])
    def revoke_directive(directive_id: int) -> Directive:
        d = ceo_or_503().revoke(directive_id)
        if d is None:
            raise HTTPException(404, f'no directive {directive_id}')
        return Directive.model_validate(d)

    @app.get('/api/settings', response_model=SettingsState, tags=['ceo'])
    def get_settings() -> SettingsState:
        """The settings the owner can change in the app, as forms: each value, a suggested one and its limits."""
        return SettingsState.model_validate(ctx.form.state())

    @app.post('/api/settings/{group}', response_model=SettingGroup, tags=['ceo'])
    def post_settings(group: str, body: SettingsIn) -> SettingGroup:
        """Save one form. Costs and risk limits count from today; earlier days keep the values they had."""
        try:
            g = ctx.form.save(group, body.values)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if g is None:
            raise HTTPException(404, f'no settings group {group!r}')
        return SettingGroup.model_validate(g)

    @app.get('/api/glossary', response_model=list[GlossaryEntry], tags=['ceo'])
    def get_glossary() -> list[GlossaryEntry]:
        """Every indicator and measure the app shows, defined once."""
        return [GlossaryEntry.model_validate(g) for g in ceo_or_503().glossary()]

    def assistant_or_503() -> Any:
        if ctx.assistant is None:
            raise HTTPException(503, 'the assistant is not running')
        return ctx.assistant

    @app.get('/api/assistant', response_model=AssistantStatus, tags=['assistant'])
    def get_assistant() -> AssistantStatus:
        """Whether the assistant is on (it needs a Claude credential on the server), its model and its budget."""
        return AssistantStatus.model_validate(assistant_or_503().status())

    @app.post('/api/assistant', response_model=AssistantReply, tags=['assistant'])
    def post_assistant(body: AssistantRequest) -> AssistantReply:
        """Ask the assistant about the page you are on. It reads the app through its tools and can only
        propose directives; nothing is issued until you confirm one."""
        return AssistantReply.model_validate(assistant_or_503().ask(body))

    @app.get('/api/tools', response_model=list[ToolSpec], tags=['assistant'])
    def get_tools() -> list[ToolSpec]:
        """The app functions an LLM may call: the same list the assistant and the MCP server use."""
        return [ToolSpec.model_validate(t) for t in assistant_or_503().tools()]

    def sims_or_503() -> Any:
        if ctx.sims is None:
            raise HTTPException(503, 'simulations are off ([sims] enabled)')
        return ctx.sims

    @app.get('/api/sims', response_model=Simulations, tags=['simulations'])
    def get_sims() -> Simulations:
        """Simulations of the whole fund on synthetic markets: every batch, newest first, and what a new one would use.
        Simulated money on made-up markets: a test of how the fund works, never a result of the fund."""
        if ctx.sims is None:
            return Simulations(enabled=False)
        return Simulations.model_validate(ctx.sims.overview())

    @app.post('/api/sims', response_model=SimBatchDetail, tags=['simulations'])
    def post_sims(body: SimPlanIn) -> SimBatchDetail:
        """Start a batch of simulated funds under the settings in force now. One batch runs at a time."""
        from .sims.service import Busy
        try:
            return SimBatchDetail.model_validate(sims_or_503().start(**body.model_dump()))
        except (Busy, ValueError) as e:
            raise HTTPException(422, str(e)) from None

    def sim_or_404(got: Any) -> Any:
        if got is None:
            raise HTTPException(404, 'no such simulation')
        return got

    @app.get('/api/studies', response_model=Studies, tags=['simulations'])
    def get_studies() -> Studies:
        """Studies: agents trained once on recorded history, then thousands of funds simulated with what they learned.
        Simulated money on made-up markets, never a result of the fund."""
        if ctx.sims is None:
            return Studies(enabled=False)
        return Studies.model_validate(ctx.sims.studies.overview())

    @app.post('/api/studies', response_model=StudyDetail, tags=['simulations'])
    def post_study(body: StudyPlanIn) -> StudyDetail:
        """Start a study under the settings in force now. One runs at a time."""
        from .sims.service import Busy
        try:
            return StudyDetail.model_validate(sims_or_503().studies.start(**body.model_dump()))
        except (Busy, ValueError) as e:
            raise HTTPException(422, str(e)) from None

    @app.get('/api/studies/{study}', response_model=StudyDetail, tags=['simulations'])
    def get_study(study: int) -> StudyDetail:
        """One study: its training, how many funds lasted, and what each floor and each strategy made."""
        return StudyDetail.model_validate(sim_or_404(sims_or_503().studies.study(study)))

    @app.get('/api/studies/{study}/agents', response_model=list[StudyAgent], tags=['simulations'])
    def get_study_agents(study: int) -> list[StudyAgent]:
        """Every agent of the study's training and how far it got."""
        return [StudyAgent.model_validate(a) for a in sim_or_404(sims_or_503().studies.agents(study))]

    @app.get('/api/studies/{study}/pay', response_model=StudyPay, tags=['simulations'])
    def get_study_pay(study: int, goal: float | None = Query(None, ge=1000, le=10_000_000)) -> StudyPay:
        """How many of the study's funds could pay their CEO, by money invested and by steps of pay up to `goal` a year after
        tax. Hosting is paid first and pay comes out of profit."""
        return StudyPay.model_validate(sim_or_404(sims_or_503().studies.pay(study, goal)))

    @app.get('/api/studies/{study}/funds/{n}', response_model=SimReplay, tags=['simulations'])
    def get_study_fund(study: int, n: int) -> SimReplay:
        """One simulated fund of a study, worked out again from its seed: everything a replay shows."""
        return SimReplay.model_validate(sim_or_404(sims_or_503().studies.replay(study, n)))

    @app.post('/api/studies/{study}/stop', response_model=StudyDetail, tags=['simulations'])
    def stop_study(study: int) -> StudyDetail:
        """Stop a study. The funds that finished stay."""
        return StudyDetail.model_validate(sim_or_404(sims_or_503().studies.stop(study)))

    @app.post('/api/studies/{study}/delete', response_model=Studies, tags=['simulations'])
    def delete_study(study: int) -> Studies:
        """Delete a study and its funds."""
        sim_or_404(sims_or_503().studies.delete(study) or None)
        return Studies.model_validate(ctx.sims.studies.overview())

    @app.get('/api/sims/{batch}', response_model=SimBatchDetail, tags=['simulations'])
    def get_sim_batch(batch: int) -> SimBatchDetail:
        """One batch: every run's progress or result, and the spread across them."""
        return SimBatchDetail.model_validate(sim_or_404(sims_or_503().batch(batch)))

    @app.get('/api/sims/{batch}/runs/{n}', response_model=SimReplay, tags=['simulations'])
    def get_sim_replay(batch: int, n: int) -> SimReplay:
        """One finished run, day by day, to replay at any speed."""
        return SimReplay.model_validate(sim_or_404(sims_or_503().replay(batch, n)))

    @app.post('/api/sims/{batch}/stop', response_model=SimBatchDetail, tags=['simulations'])
    def stop_sim_batch(batch: int) -> SimBatchDetail:
        """Stop a batch. The runs that finished stay."""
        return SimBatchDetail.model_validate(sim_or_404(sims_or_503().stop(batch)))

    @app.post('/api/sims/{batch}/delete', response_model=Simulations, tags=['simulations'])
    def delete_sim_batch(batch: int) -> Simulations:
        """Delete a batch and its replays."""
        sim_or_404(sims_or_503().delete(batch) or None)
        return Simulations.model_validate(ctx.sims.overview())

    @app.get('/asyncapi.json', include_in_schema=False)
    def get_asyncapi() -> JSONResponse:
        return JSONResponse(contract.asyncapi())

    @app.websocket('/ws')
    async def ws(socket: WebSocket) -> None:
        await socket.accept()
        # Subscribe before building the snapshot, with no await in between, so nothing is missed.
        q = hub.subscribe()
        try:
            evs = sorted(source.events(), key=lambda e: e.seq)[-EVENTS_IN_SNAPSHOT:]
            snap = hub.snapshot(ctx.status(), ctx.trials(), evs, ctx.floor.snapshot())
            await socket.send_text(snap.model_dump_json())
            while True:
                text = await q.get()
                if text is None:
                    await socket.close(code=1013)  # too far behind: reconnect for a fresh snapshot
                    return
                await socket.send_text(text)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.unsubscribe(q)

    async def push_newest(socket: WebSocket, service: Any) -> None:
        """Send a service's message now and each newer one, until the client leaves."""
        await socket.accept()
        q = service.subscribe()

        async def send() -> None:
            await socket.send_text(service.message().model_dump_json())
            while True:
                await socket.send_text(await q.get())

        async def gone() -> None:
            while (await socket.receive())['type'] != 'websocket.disconnect':
                pass

        # Watch for the client leaving too: with no price moving there may be nothing to send it.
        tasks = [asyncio.create_task(send()), asyncio.create_task(gone())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            service.unsubscribe(q)
            for t in tasks:
                t.cancel()
            # Not gather: cancelled here, it raises a new CancelledError that the caller's cancel scope does not know.
            await asyncio.wait(tasks)
            for t in tasks:
                if not t.cancelled():
                    t.exception()      # a send to a client that has gone

    @app.websocket('/ws/live')
    async def ws_live(socket: WebSocket) -> None:
        await push_newest(socket, ctx.live)

    @app.websocket('/ws/markets')
    async def ws_markets(socket: WebSocket) -> None:
        await push_newest(socket, ctx.markets)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            spec = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
            app.openapi_schema = contract.add_stream_components(spec)
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]

    if settings.static_dir and os.path.isdir(settings.static_dir):
        _serve_client(app, settings.static_dir)
    return app


def _serve_client(app: FastAPI, root: str) -> None:
    """Serve the built client; unknown paths get index.html so the client router handles them."""
    root = os.path.realpath(root)
    index = os.path.join(root, 'index.html')

    @app.get('/{path:path}', include_in_schema=False)
    def client(path: str) -> FileResponse:
        if path.startswith(('api/', 'ws')):
            raise HTTPException(404)
        full = os.path.realpath(os.path.join(root, path))
        if path and full.startswith(root + os.sep) and os.path.isfile(full):
            return FileResponse(full)
        return FileResponse(index)
