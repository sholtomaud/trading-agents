import { test, describe } from 'node:test';
import assert from 'node:assert';
import { formatAssistantText } from '../src/services/safe-format.ts';

describe('formatAssistantText', () => {
  test('escapes HTML', () => {
    assert.strictEqual(formatAssistantText('<img src=x onerror=alert(1)> & "q"'), '<p>&lt;img src=x onerror=alert(1)&gt; &amp; &quot;q&quot;</p>');
  });

  test('paragraphs on blank lines, line breaks within', () => {
    assert.strictEqual(formatAssistantText('one\ntwo\n\nthree'), '<p>one<br>two</p><p>three</p>');
  });

  test('bold, and nothing else becomes markup', () => {
    assert.strictEqual(formatAssistantText('a **b** c *d* `e`'), '<p>a <strong>b</strong> c *d* `e`</p>');
    assert.strictEqual(formatAssistantText('**<b>x</b>**'), '<p><strong>&lt;b&gt;x&lt;/b&gt;</strong></p>');
    assert.strictEqual(formatAssistantText('an ** unclosed'), '<p>an ** unclosed</p>');
  });

  test('bullet and numbered lists', () => {
    assert.strictEqual(formatAssistantText('Points:\n- one\n* **two**\n\n1. a\n2. b'), '<p>Points:</p><ul><li>one</li><li><strong>two</strong></li></ul><ol><li>a</li><li>b</li></ol>');
  });

  test('empty text is empty', () => {
    assert.strictEqual(formatAssistantText('  \n '), '');
  });
});
