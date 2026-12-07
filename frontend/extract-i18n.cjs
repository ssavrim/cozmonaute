// Use the TypeScript parser so escaped quotes and nested expressions are extracted exactly.
const fs = require('node:fs');
const ts = require('typescript');
const messages = new Set();
for (const name of fs.readdirSync('frontend/ts').filter(name => name.endsWith('.ts'))) {
  const source = ts.createSourceFile(name, fs.readFileSync('frontend/ts/' + name, 'utf8'), ts.ScriptTarget.Latest, true);
  function visit(node) {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === 't'
        && node.arguments.length && ts.isStringLiteralLike(node.arguments[0])) messages.add(node.arguments[0].text);
    ts.forEachChild(node, visit);
  }
  visit(source);
}
process.stdout.write(JSON.stringify([...messages].sort()));
