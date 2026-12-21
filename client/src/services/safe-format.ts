/**
 * The assistant's text as safe markup: everything is escaped first, then only paragraphs, line
 * breaks, **bold** and `-`/`*`/`1.` lists become tags. No other markup can come through.
 */
import { escapeHtml } from './format.ts';

const inline = (line: string) => escapeHtml(line).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');

const BULLET = /^\s*[-*]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;

interface List {
  tag: 'ul' | 'ol';
  items: string[];
}

export function formatAssistantText(text: string): string {
  const out: string[] = [];
  for (const block of text.replace(/\r\n?/g, '\n').split(/\n\s*\n/)) {
    const lines = block.split('\n').filter((l) => l.trim() !== '');
    let para: string[] = [];
    let list: List | null = null;
    const flushPara = () => {
      if (para.length) out.push(`<p>${para.map(inline).join('<br>')}</p>`);
      para = [];
    };
    const flushList = () => {
      if (list) out.push(`<${list.tag}>${list.items.map((i) => `<li>${inline(i)}</li>`).join('')}</${list.tag}>`);
      list = null;
    };
    for (const line of lines) {
      const b = line.match(BULLET);
      const n = b ? null : line.match(NUMBERED);
      const tag = b ? 'ul' : n ? 'ol' : null;
      if (tag) {
        flushPara();
        if (list && (list as List).tag !== tag) flushList();
        if (!list) list = { tag, items: [] };
        (list as List).items.push((b ?? n)![1]);
      } else {
        flushList();
        para.push(line.trim());
      }
    }
    flushPara();
    flushList();
  }
  return out.join('');
}
