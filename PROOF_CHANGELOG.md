# Proof Attestation Changelog

Append-only cryptographic proof ledger. Each entry chains its attestation digest to the previous entry so editing or removing historical proof records breaks the chain. Entries before the SHA-384 migration are SHA-256 and stay verifiable; the chain cannot return to SHA-256 once it has moved on.

## 2026-12-16T13:21:36Z — `f5fb838` (PASS)

- **Commit:** `f5fb838`
- **Timestamp:** `2026-12-16T13:21:36Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `1387ce502adeef583538e96242ca802938c9359e50c5edb427bd7e40d80ea52aafd76529e21ccf09ddf6fedf155134e9`
- **Verdict:** `PASS`
- **Summary:** Initial seal: harness, workflows, hooks, vendored engines, fixtures and every test from work packages 0 to 7
- **Previous Attestation:** `000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000`
- **Attestation SHA-384:** `4ba10a29e368c4d00fa09d08121cfa66ed105b99422e38c807ef3f490b394ebfca326d32ccca6cbd0c9535a509264870`

## 2026-12-17T08:30:47Z — `ca2c42c` (PASS)

- **Commit:** `ca2c42c`
- **Timestamp:** `2026-12-17T08:30:47Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `140bdf65e954f61f2b840126193e578fc526ac0fc21037303ea962fb0b4a38c0e3535a41318f4f6c0a21a587f96657a1`
- **Verdict:** `PASS`
- **Summary:** Add tests/test_e2e_image.py (new test, nothing weakened); screenshot baselines re-recorded in the pinned Playwright image
- **Previous Attestation:** `4ba10a29e368c4d00fa09d08121cfa66ed105b99422e38c807ef3f490b394ebfca326d32ccca6cbd0c9535a509264870`
- **Attestation SHA-384:** `600fbfd9d1cf239a2347c17af29f46252f3370f05b9147687acadb32f2c4100b824f0809d57dff7f00c84d004ee75f2a`

## 2026-12-17T08:36:26Z — `e0d3e10` (PASS)

- **Commit:** `e0d3e10`
- **Timestamp:** `2026-12-17T08:36:26Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `718ada3813109eccd7570660d80b17af39327343a600ff824fa435c259fe2ba12eec7b3cc4c161ffd9a5627ea9ad9258`
- **Verdict:** `PASS`
- **Summary:** Add server/tests/test_refresh_visible.py (new test, nothing weakened)
- **Previous Attestation:** `600fbfd9d1cf239a2347c17af29f46252f3370f05b9147687acadb32f2c4100b824f0809d57dff7f00c84d004ee75f2a`
- **Attestation SHA-384:** `4fd7e75b45f5f8e0bf8da7f6c742edcc07e55635a77809f4b5f8ea359c998635c67a0642f1db9e6e1c0a8a1d00f48d17`

## 2026-12-17T11:08:29Z — `8381212` (PASS)

- **Commit:** `8381212`
- **Timestamp:** `2026-12-17T11:08:29Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `42a67a96876565c3cda532b7b7cefe324be62fb634bc3125a3b0f252a863357c248bb1ffe5b096da1889461c8c973b19`
- **Verdict:** `PASS`
- **Summary:** Phase 1 trading floor: new test files only (server/tests/test_floor.py, client floor tests, e2e/floor.spec.ts); trials-list baseline re-recorded in the pinned Playwright image
- **Previous Attestation:** `4fd7e75b45f5f8e0bf8da7f6c742edcc07e55635a77809f4b5f8ea359c998635c67a0642f1db9e6e1c0a8a1d00f48d17`
- **Attestation SHA-384:** `e5cd91189cdb47a9c6ab62312f1ebedfb720ef408d5be02bed6cd82e5ccfa45d8e1acc5b85165d52cb994df3410a4d64`

## 2026-12-17T12:08:35Z — `9fce282` (PASS)

- **Commit:** `9fce282`
- **Timestamp:** `2026-12-17T12:08:35Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `e1dbc26cccf887253dcf9faf7a068c61a1af2d297d0f16b1e3e1be5e75d81b87ac3feb0a52771a5b0ae93c462c11ae81`
- **Verdict:** `PASS`
- **Summary:** Lab job pool, data cache, method plug-ins and ledger: new test files only
- **Previous Attestation:** `e5cd91189cdb47a9c6ab62312f1ebedfb720ef408d5be02bed6cd82e5ccfa45d8e1acc5b85165d52cb994df3410a4d64`
- **Attestation SHA-384:** `e80a17135591a6b9e62aa8a2b01fa9f1fd9c0fa9834d4f16c8054a732d3c2f5570e68d337b6fcaf0a3e0c67a257c2703`

## 2026-12-17T12:44:14Z — `ce057da` (PASS)

- **Commit:** `ce057da`
- **Timestamp:** `2026-12-17T12:44:14Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `3ef047003e7d68370dc6767d283a207fd52c95ff603af9138b719af5c7ce16ce1e4479b18975b30dc8078fa81142d849`
- **Verdict:** `PASS`
- **Summary:** Rooms, trainee agents, graduation gate and Trainees pages: new test files only
- **Previous Attestation:** `e80a17135591a6b9e62aa8a2b01fa9f1fd9c0fa9834d4f16c8054a732d3c2f5570e68d337b6fcaf0a3e0c67a257c2703`
- **Attestation SHA-384:** `872b38d5a2d60523fd8720797c60b34998f0ce66cf43dcc510c352a6fb011b8fde23b8aa4fe9ec3a00aae6b73272cede`

## 2026-12-17T20:56:22Z — `35ad8b5` (PASS)

- **Commit:** `35ad8b5`
- **Timestamp:** `2026-12-17T20:56:22Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `b929efbbee8bc6ee1330ecda057a2bd6d9cab9438987c144f77fdc40b1c220fb238c600962eb54920c230d184776f8fd`
- **Verdict:** `PASS`
- **Summary:** Adds new tests for the strategy pool, forward runner, traders, fund API, gate tuning, ticker and world clock, and re-records screenshot baselines because the header grew. No existing test was changed.
- **Previous Attestation:** `872b38d5a2d60523fd8720797c60b34998f0ce66cf43dcc510c352a6fb011b8fde23b8aa4fe9ec3a00aae6b73272cede`
- **Attestation SHA-384:** `a180ff6502375a7f432215ad913d82452ae24632888bee3b9342ab7022c6a0f5b910b0f9d44a5ed132bea562548faab8`

## 2026-12-19T09:25:09Z — `c365fd6` (PASS)

- **Commit:** `c365fd6`
- **Timestamp:** `2026-12-19T09:25:09Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `b3854159bc42fe85f9650029a0ce66968a2473693453cf4fdac58b2d63edaa9631caa4424d77e9f82be60e3a601cc92d`
- **Verdict:** `PASS`
- **Summary:** Pins the Proof Tamper Gate action to agentic-uplift b6e3331, which reads the schema 2 (SHA-384) lock this repository already uses; the old pin only read schema 1. Only the workflow pin changed; no test was changed.
- **Previous Attestation:** `a180ff6502375a7f432215ad913d82452ae24632888bee3b9342ab7022c6a0f5b910b0f9d44a5ed132bea562548faab8`
- **Attestation SHA-384:** `8c0d7d95db428c5433c12249fcda8d07f7ac430db0b2a6f164673c4db0d307a50e88200fc9d0b5a28174ad10d595912e`

## 2026-12-19T09:53:03Z — `31ee7bf` (PASS)

- **Commit:** `31ee7bf`
- **Timestamp:** `2026-12-19T09:53:03Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `a9276d8619282ad305a14a748a2f091416e6f40ca9fe639e027baa2822274273c7023f97bd2eb15f2aeebe4e60d72210`
- **Verdict:** `PASS`
- **Summary:** Adds new tests for the treasury, runway forecast, headline, alerts, directives, glossary, lock order and the CEO pages, and re-records screenshot baselines because the header gained a CEO tab. No sealed test was changed.
- **Previous Attestation:** `8c0d7d95db428c5433c12249fcda8d07f7ac430db0b2a6f164673c4db0d307a50e88200fc9d0b5a28174ad10d595912e`
- **Attestation SHA-384:** `10fe8289bc0fa4717ec7cc435dbf1435095c6d2741ffa37a6a91b6b29cfdf306ed935799bc43b40495d2ee65878c6398`

## 2026-12-21T03:54:40Z — `1acb030` (PASS)

- **Commit:** `1acb030`
- **Timestamp:** `2026-12-21T03:54:40Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `84582da2b6743db37c20dfc764c20eb81b37ef1529fc97d91d8554f07ed86a0494ac3f100c7c74c5adbd1dae3b670752`
- **Verdict:** `PASS`
- **Summary:** Adds new tests for the neuro (NEAT-style) method family, adaptive family selection and the neuro family label. No existing test was changed.
- **Previous Attestation:** `10fe8289bc0fa4717ec7cc435dbf1435095c6d2741ffa37a6a91b6b29cfdf306ed935799bc43b40495d2ee65878c6398`
- **Attestation SHA-384:** `79c98dc79af9e5fbaac1cfa3f3af778f113bda12ae0c1d91d9c3b0ccb96d4e0e6c1c1dc47cd771107fbd964702cb3dbb`

## 2026-12-21T07:50:53Z — `8e14b98` (PASS)

- **Commit:** `8e14b98`
- **Timestamp:** `2026-12-21T07:50:53Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `a5cced23f209a5ef033ec2bebe13b24d385b34f067286326bba50b8bfb81cb14d0443bca9587eaf3ff118e9ba91e7258`
- **Verdict:** `PASS`
- **Summary:** Adds new tests for the neuro complexity cost and median family evidence. No existing test was changed.
- **Previous Attestation:** `79c98dc79af9e5fbaac1cfa3f3af778f113bda12ae0c1d91d9c3b0ccb96d4e0e6c1c1dc47cd771107fbd964702cb3dbb`
- **Attestation SHA-384:** `22938372ae027ccf2dfacc0a753027b00f69fbc8f74dd69e6727a83619243efed596558de53b011639b97bad9de0eb8d`

## 2026-12-21T07:57:17Z — `df318ae` (PASS)

- **Commit:** `df318ae`
- **Timestamp:** `2026-12-21T07:57:17Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `b7fd9c0389d8f0acefe67c35f76413365cae0ec9d8d885170f6ae4a293a6a84676a6f44bfefdf1d0d0b9ce3f6a7bd543`
- **Verdict:** `PASS`
- **Summary:** Adds new tests for validation folds and deflated-Sharpe promotion, after merging main (PR 14 and 17). No existing test was changed.
- **Previous Attestation:** `22938372ae027ccf2dfacc0a753027b00f69fbc8f74dd69e6727a83619243efed596558de53b011639b97bad9de0eb8d`
- **Attestation SHA-384:** `d7595b4985a65735b94f836a3c1581b46cb5dae6f5be83098f285362354435dd07525d07e4f2bb530f7f335b79804877`

## 2026-12-21T08:11:03Z — `1760064` (PASS)

- **Commit:** `1760064`
- **Timestamp:** `2026-12-21T08:11:03Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `957113eefd98537ea0853e36a59951ab7ac02a2c1b479b1a15c07171c68512fba415d0ffdc60fdff6428691948003209`
- **Verdict:** `PASS`
- **Summary:** Merge main (validation folds, PR 16) into the assistant and map branch. The re-seal adds PR 16's new tests, and covers this branch's own new tests adjusted so they also hold after PR 12: the leaderboard fixture carries the paging fields, and two navigation tests open Strategies rather than Risk. No test on main was changed; the requirements.txt change is this branch's anthropic pin, already flagged for allow-harness-change.
- **Previous Attestation:** `d7595b4985a65735b94f836a3c1581b46cb5dae6f5be83098f285362354435dd07525d07e4f2bb530f7f335b79804877`
- **Attestation SHA-384:** `2c996ee7edc336b4b708622bf4322ade26e0e5b839cb20437bb6a84426ae5d1cd73e84c8ddbab748eb07600281e6b4f0`

## 2026-12-21T08:17:24Z — `966c8ad` (PASS)

- **Commit:** `966c8ad`
- **Timestamp:** `2026-12-21T08:17:24Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `d92c3592da3e68e814225d39ddf2d9434129ed161924b139a9f787d566cab2567610b62957e595f0575459dfe818fc40`
- **Verdict:** `PASS`
- **Summary:** Merge the assistant and map branch (PR 11) into the page audit branch. The re-seal adds PR 11's tests; the menu test now expects PR 11's Map tab after CEO. No test on main was weakened.
- **Previous Attestation:** `2c996ee7edc336b4b708622bf4322ade26e0e5b839cb20437bb6a84426ae5d1cd73e84c8ddbab748eb07600281e6b4f0`
- **Attestation SHA-384:** `62d6f47d1674950b110aa93fdc8c1ea407fb2f4c26c0dd4cbe7fc3f010ccdd061b518d3b2053ff727f93da8d8dca73a1`

## 2026-12-21T12:30:18Z — `593d504` (PASS)

- **Commit:** `593d504`
- **Timestamp:** `2026-12-21T12:30:18Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `c50a0e6d3e58cb1acf9a660ec978b618b7cbf7f3e9561a6371b53b6c3cb5d1492717ff1fc6e56ad295b5896e399f1f23`
- **Verdict:** `PASS`
- **Summary:** Adds a new test for the assistant's glossary tool returning every entry. No existing test was changed.
- **Previous Attestation:** `62d6f47d1674950b110aa93fdc8c1ea407fb2f4c26c0dd4cbe7fc3f010ccdd061b518d3b2053ff727f93da8d8dca73a1`
- **Attestation SHA-384:** `98b3b3f5b903ab7f03977f57e24f4d0fca45ebb16d9d2ecf35c6a73244f34f0faa995fa8257f1b95c741231b1486d626`

## 2026-12-21T17:22:48Z — `03c7a3c` (PASS)

- **Commit:** `03c7a3c`
- **Timestamp:** `2026-12-21T17:22:48Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `7214514170fd1808774882fdf92cc3d92e9b1c00de99e08423af7b48175a52c74e68dcce57d6e4d5153759a58dd8ecf1`
- **Verdict:** `PASS`
- **Summary:** Merge main (PRs 11, 12, 16) and the glossary fix (PR 23) into the strategy author branch; the re-seal keeps this branch's new author tests. No existing test was changed.
- **Previous Attestation:** `98b3b3f5b903ab7f03977f57e24f4d0fca45ebb16d9d2ecf35c6a73244f34f0faa995fa8257f1b95c741231b1486d626`
- **Attestation SHA-384:** `ae0964c20fb94a8bbdf81e4a20ff73b62015d4b27105f91b992ceea0a64649b741c845cd3d30ecdd0a522d4a24326df8`

## 2026-12-22T11:34:18Z — `501fb1b` (PASS)

- **Commit:** `501fb1b`
- **Timestamp:** `2026-12-22T11:34:18Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `a4e0a42631159bc5864f53ec790cdab8d15ac267b8183aeb6491ab74695f9be5967d01235a5ac4811e5a557e1f0c997a`
- **Verdict:** `PASS`
- **Summary:** Adds tests for floor positions, risk and hedging (server, client unit and browser), on top of the live-prices tests of PR 27. The two floor page screenshots are re-recorded because the page gained a panel. No existing test was changed.
- **Previous Attestation:** `ae0964c20fb94a8bbdf81e4a20ff73b62015d4b27105f91b992ceea0a64649b741c845cd3d30ecdd0a522d4a24326df8`
- **Attestation SHA-384:** `909a099b8fb51761233950465717cb745353f0c3e9f568703d28302951fc30d6de4bdebaf5981cc0ab3d54f17c122c32`

## 2026-12-22T12:06:38Z — `b98c507` (PASS)

- **Commit:** `b98c507`
- **Timestamp:** `2026-12-22T12:06:38Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `0f29e9cbb138cc3a6f09f0067512c5ba3043d65285a9cdb345a3c59025bd30b53052cc858e6ed42d695bde67afd62fe3`
- **Verdict:** `PASS`
- **Summary:** Adds tests for the traders' risk decisions (server, client unit and browser). The two floor page screenshots are re-recorded because the page gained a panel. No existing test was changed.
- **Previous Attestation:** `909a099b8fb51761233950465717cb745353f0c3e9f568703d28302951fc30d6de4bdebaf5981cc0ab3d54f17c122c32`
- **Attestation SHA-384:** `377a750e26fb95628e61a3804926222b70875d9f08a6225f4577c269796498ea06915f480d2dfdd91e01ccfb4fb44404`

## 2026-12-22T12:15:36Z — `f206d3f` (PASS)

- **Commit:** `f206d3f`
- **Timestamp:** `2026-12-22T12:15:36Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `4c6b11041fba9a2439bca61ffaabd9e515378d218468d4e2e5dd41eb06a3db02243142a14ed91e51a04880f2e68b6e59`
- **Verdict:** `PASS`
- **Summary:** Seals the CEO and Home briefing tests (test_briefing.py, test_headline_plain.py, briefing-view.test.ts, briefing.spec.ts) on top of PR 38. No existing test changed; CEO and Home screenshot baselines were re-recorded because both pages open with the briefing.
- **Previous Attestation:** `377a750e26fb95628e61a3804926222b70875d9f08a6225f4577c269796498ea06915f480d2dfdd91e01ccfb4fb44404`
- **Attestation SHA-384:** `f367b61e78182b9570596de867a217bdaf20543c7f2a873493051df53b6f35ce06a18659277b0030727c66c56d482051`

## 2026-12-22T22:06:55Z — `0720c54` (PASS)

- **Commit:** `0720c54`
- **Timestamp:** `2026-12-22T22:06:55Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `11a5271bb6888707ce460c0de328c57a8ef12ed8f7daa53899841a6863aa70a7ca6facd17d045df010dd937c181e921f`
- **Verdict:** `PASS`
- **Summary:** Adds tests for the settings forms (test_settings_form.py, test_settings_book.py, settings-form.test.ts, settings.spec.ts). The CEO (390 px) and Treasury screenshots are re-recorded because the pages gained a Settings link. No existing test was changed.
- **Previous Attestation:** `f367b61e78182b9570596de867a217bdaf20543c7f2a873493051df53b6f35ce06a18659277b0030727c66c56d482051`
- **Attestation SHA-384:** `f3b90f144b87e06f9a90d321e57e6eab576cc8ac2b6c8ad15dc518b67feb83b8a012664626bb7e137b2e95fc41ecd7cb`

## 2026-12-23T01:28:42Z — `80ca8ec` (PASS)

- **Commit:** `80ca8ec`
- **Timestamp:** `2026-12-23T01:28:42Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `e5e7812c52ebbb68eb71da9c81e2dfe4e7785cb0b4bd305a5623f3d0a51bb62b57cc9803245d797360e165e8635c9ae2`
- **Verdict:** `PASS`
- **Summary:** New tests only: the owner's money answers and capital flows (server), the owner view and the CEO page's Your money panel (client); CEO screenshots re-recorded for the new panel.
- **Previous Attestation:** `f3b90f144b87e06f9a90d321e57e6eab576cc8ac2b6c8ad15dc518b67feb83b8a012664626bb7e137b2e95fc41ecd7cb`
- **Attestation SHA-384:** `4c621f1e0bc6bfebd3ccc5c577eac969644c29c82c6620f8b9263516ecc7827913367c2d4023c8a7fdcf9367fcaf5063`

## 2026-12-23T03:15:21Z — `24e6615` (PASS)

- **Commit:** `24e6615`
- **Timestamp:** `2026-12-23T03:15:21Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `0a44f14d20b165d93e2aa891d54bb07a509a251224dde1cac90e58314388e0d4327381643479d39a6b0487618223d9bd`
- **Verdict:** `PASS`
- **Summary:** Re-seals after merging main (PRs 41, 42 and 44) into PR 45. Adds the tests for the minute-bar strategy families, the minute rooms and their labels. No existing test changed.
- **Previous Attestation:** `4c621f1e0bc6bfebd3ccc5c577eac969644c29c82c6620f8b9263516ecc7827913367c2d4023c8a7fdcf9367fcaf5063`
- **Attestation SHA-384:** `8d26fa6fc18ed11f545bb4be586e9cbf282beca668b96a170144b727530f0d167ffdab8d3a88f0b655825a70b79b0f6c`

## 2026-12-23T03:48:42Z — `705a2d3` (PASS)

- **Commit:** `705a2d3`
- **Timestamp:** `2026-12-23T03:48:42Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `3770d4b4c291dc2da0f53a7bb41e96445b07bbcee762a1367da21a74369454a025c82190a0963395a10c9d52e881725f`
- **Verdict:** `PASS`
- **Summary:** New tests only: the overnight verdict (server) and the Tonight panel (client); CEO screenshots re-recorded for the new panel.
- **Previous Attestation:** `8d26fa6fc18ed11f545bb4be586e9cbf282beca668b96a170144b727530f0d167ffdab8d3a88f0b655825a70b79b0f6c`
- **Attestation SHA-384:** `d128b483dce97a9cd739e6eab6c40d051890fea834d839c6916c7a256c42c21171e92bf5ace2f788dfafc9eab2dc0824`

## 2026-12-23T04:28:13Z — `46930b8` (PASS)

- **Commit:** `46930b8`
- **Timestamp:** `2026-12-23T04:28:13Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `d26fb495d9ac4ff084b2b95d109d50053a3ea23f1ce61cb6f7bacec82ad8ac14f07ecb36ff3e1eb8f9893a139b4eeb9a`
- **Verdict:** `PASS`
- **Summary:** Re-seals after merging PR 46 (the Tonight panel) into PR 49. Replaces the PR 49 branch's own entry of 2026-12-23T04:21:58Z, which never reached main, so the chain follows PR 46. Adds the tests for the fund simulations (server, client, Playwright). No existing test changed.
- **Previous Attestation:** `d128b483dce97a9cd739e6eab6c40d051890fea834d839c6916c7a256c42c21171e92bf5ace2f788dfafc9eab2dc0824`
- **Attestation SHA-384:** `9a9e7e3f71897a8a7e8ffd12996b6e8a7e6cb203fcea5de18771e46f02169fdb045853f45b8b7e03e70f7156b1cd8a39`

## 2026-12-23T04:38:12Z — `cca9796` (PASS)

- **Commit:** `cca9796`
- **Timestamp:** `2026-12-23T04:38:12Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `0984d3c29b10f9a1a7e0f74a03f90764cc8bece1340108b1c9e2058416176e370af8419af90b9e6fcbe6a2f983228bbf`
- **Verdict:** `PASS`
- **Summary:** Seal the market leaderboard tests (issue #47): server boards, poller and socket, client views and windows, and browser tests. New files only; no existing test changed.
- **Previous Attestation:** `9a9e7e3f71897a8a7e8ffd12996b6e8a7e6cb203fcea5de18771e46f02169fdb045853f45b8b7e03e70f7156b1cd8a39`
- **Attestation SHA-384:** `d96c88179edb8c93f27576cecdf4d3c5f8a8fb3e7d97ee7bcdad80af893e7f360663a6d1bd4f4f496d14f2edb6540e04`

## 2027-01-01T07:13:14Z — `7c93c2c` (PASS)

- **Commit:** `7c93c2c`
- **Timestamp:** `2027-01-01T07:13:14Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `d04c0a0bccd7acec356383da9c84fc7f35a0c59ea18fce4d87fedafbe00bba65bb722559d7758ffb9d55641231341fcc`
- **Verdict:** `PASS`
- **Summary:** Seal the tests for starting the fund again (issue #55): server book and API, client view and browser tests. New files only; no existing test changed.
- **Previous Attestation:** `d96c88179edb8c93f27576cecdf4d3c5f8a8fb3e7d97ee7bcdad80af893e7f360663a6d1bd4f4f496d14f2edb6540e04`
- **Attestation SHA-384:** `ac78794449a373a49a64b3b63d9cd4137e29da961d189cd86cbb23c16f83453c1f30aecd1431b895ee9da725dfdddb63`

## 2027-01-01T07:26:51Z — `9704b7a` (PASS)

- **Commit:** `9704b7a`
- **Timestamp:** `2027-01-01T07:26:51Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `c23d59bc27c74b77d23fb00bb43b509573eae3135f3d469557d5a5c7b0af74fae6e62d32973ff4eb31ee272166927aea`
- **Verdict:** `PASS`
- **Summary:** Merged with the tests for starting the fund again (pull request 56). The Fund page replaces the CEO page and Home at the front of the app, so existing tests changed: nav.test.ts for the five-tab menu, and browser and context tests that opened / or /ceo now open /details or /floors, with their screenshots re-recorded for the new header. Two assertions that Home lists recent activity went with Home; the same list is still tested on Seed trials. New: fund-page.spec.ts, fund-page-view.test.ts, test_trader_pnl.py.
- **Previous Attestation:** `ac78794449a373a49a64b3b63d9cd4137e29da961d189cd86cbb23c16f83453c1f30aecd1431b895ee9da725dfdddb63`
- **Attestation SHA-384:** `19a8f4ae04b8754abddbbfde130f6c876b6f26fa8e50431a72a155449e18036f23ff8c91b5aec38d4f38f7599f9a6db3`

## 2027-01-01T07:42:00Z — `9bc083a` (PASS)

- **Commit:** `9bc083a`
- **Timestamp:** `2027-01-01T07:42:00Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `b5a8099d34f323d07401056c0556d69687bd1bd70de21f88162dbb8da684ab0cf2dcd1ac39044a158adec79da12060d9`
- **Verdict:** `PASS`
- **Summary:** Adds tests for training the agents once and simulating thousands of funds. simulations.spec.ts changes in two places only: it answers the new /api/studies request and opens the section that the older form moved into; every assertion is kept.
- **Previous Attestation:** `19a8f4ae04b8754abddbbfde130f6c876b6f26fa8e50431a72a155449e18036f23ff8c91b5aec38d4f38f7599f9a6db3`
- **Attestation SHA-384:** `7e60da3f2c008a259e5a2e2c37a93f3502492263931c6bf5e683149d8b5db074b6a12eccdd25f6453e411ddb322de8b0`

## 2027-01-02T02:22:29Z — `a9f64b9` (PASS)

- **Commit:** `a9f64b9`
- **Timestamp:** `2027-01-02T02:22:29Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `4b9bf4bfae13abb9e15d3b03f83a9ac0e9baf176dbf4fac6cf3a09638a852ec2a924bbafa82535ec0457b72733a3e5b9`
- **Verdict:** `PASS`
- **Summary:** Adds tests for when simulated funds could pay their CEO. No existing test changes.
- **Previous Attestation:** `7e60da3f2c008a259e5a2e2c37a93f3502492263931c6bf5e683149d8b5db074b6a12eccdd25f6453e411ddb322de8b0`
- **Attestation SHA-384:** `501409ff9692c58766c29fb126560011e4e24f8fa134867b3cc5c203e50e6c2ee48a8205b93d8ad1103fb04953f248b1`

## 2027-01-02T02:38:30Z — `69e6fe8` (PASS)

- **Commit:** `69e6fe8`
- **Timestamp:** `2027-01-02T02:38:30Z`
- **Hash Algorithm:** `sha384`
- **Proof Lock Root SHA-384:** `cb35e29ce63dad8bcd3d0aa6c9120147fce908abfc0387a17b25520592e109669bbe5f39ef8304a115b8ea1a8b4c4d6f`
- **Verdict:** `PASS`
- **Summary:** Adds tests for the explorer family and its rooms, for explorers in the simulations, and for the final test's rule on luck. No existing test or harness file changed.
- **Previous Attestation:** `501409ff9692c58766c29fb126560011e4e24f8fa134867b3cc5c203e50e6c2ee48a8205b93d8ad1103fb04953f248b1`
- **Attestation SHA-384:** `8a0ce37f07b83dcb9df391edab87d9d90281eab078045bec78f8bf557cf35237ea0a517bd214433b8fd4d01bf9af583f`
