// 用 acorn 解析原版脚本，在需要的声明之后插入 globalThis.__R 注册语句，
// 这样即使后续 UI 代码在 stub 环境里抛错，也仍能拿到引擎函数。
import fs from 'node:fs';
import * as acorn from 'acorn';

export function transform(src, targets) {
  const ast = acorn.parse(src, { ecmaVersion: 'latest', sourceType: 'script' });
  const findFn = (node) => {
    if (!node) return null;
    if (node.type === 'ArrowFunctionExpression' || node.type === 'FunctionExpression') return node;
    if (node.type === 'CallExpression') return findFn(node.callee);
    return null;
  };
  const stmt = ast.body.find(s => s.type === 'ExpressionStatement' && findFn(s.expression));
  const block = findFn(stmt?.expression)?.body;
  if (!block || block.type !== 'BlockStatement') throw new Error('IIFE body not found');
  const want = new Set(targets);
  const inserts = [];
  const seen = new Set();
  const scan = (stmts) => {
    for (const st of stmts) {
      let names = [];
      if (st.type === 'FunctionDeclaration' && st.id) names = [st.id.name];
      else if (st.type === 'VariableDeclaration') names = st.declarations.map(d => d.id.type === 'Identifier' ? d.id.name : null).filter(Boolean);
      else if (st.type === 'BlockStatement') { scan(st.body); continue; }
      for (const n of names) if (want.has(n) && !seen.has(n)) { seen.add(n); inserts.push({ pos: st.end, name: n }); }
    }
  };
  scan(block.body);
  inserts.sort((a, b) => b.pos - a.pos);
  let out = src;
  for (const { pos, name } of inserts) {
    out = out.slice(0, pos) + `;globalThis.__R.${name}=${name};` + out.slice(pos);
  }
  return { code: out, found: [...seen] };
}
