export const FORMATTERS = new Set(['pct', 'pctSup', 'usd', 'money', 'cap', 'share', 'band', 'bandSup']);
const VALUE_ARG = { fig: 1, showFig: 2, showFigHtml: 2 };
const VID_ARG = { fig: 0, showFig: 1, showFigHtml: 1 };
const NUMBER_METHODS = new Set(['toFixed', 'toLocaleString', 'toPrecision']);
const CSS_KEYS = new Set(['top', 'left', 'right', 'bottom', 'width', 'height', 'transform', 'opacity',
  'minWidth', 'maxWidth', 'minHeight', 'maxHeight', 'margin', 'padding', 'fontSize', 'flexBasis']);
const FORMAT_MODULE = /(^|\/)format(\.js)?$/;

const SPACE = '[\\s\\u00a0\\u202f]*';
const UNIT = '(?:%|％|‰|&#0*37;|&#x0*25;|&percnt;|×|bn\\b|bps?\\b|pp\\b|pct\\b|percent\\b|[BMKT]\\b)';
const CURRENCY = '(?:[$€£¥＄]|&#0*36;|&dollar;)';
export const FIGURE = new RegExp(`\\d<span class="sup">|${CURRENCY}${SPACE}\\d|\\d${SPACE}${UNIT}`);
const UNIT_AFTER = new RegExp(`^${SPACE}${UNIT}`);
const CURRENCY_BEFORE = new RegExp(`${CURRENCY}${SPACE}$`);
const CSS = /\b(?:hsla?|rgba?|translate[XY]?|scale|calc)\([^)"'<>]*\)|style="[^"<>]*"|#[0-9A-Fa-f]{3,8}\b/g;
const OPEN_STYLE = /style="[^"<>]*$/;
const GAP = '\u0001';

export const hasFigure = (text) => FIGURE.test(text.replace(CSS, ''));

const nearestAssignment = (ancestors) => [...ancestors].reverse().find((a) => a.type === 'AssignmentExpression');

const isStyleAssignment = (node) => node && node.left.type === 'MemberExpression'
  && node.left.object.type === 'MemberExpression' && node.left.object.property.name === 'style';

const isCssValue = (ancestors) => {
  const parent = ancestors[ancestors.length - 1];
  return parent && parent.type === 'Property' && CSS_KEYS.has(parent.key.name ?? parent.key.value);
};

const styleContext = (context, node) => {
  const ancestors = context.sourceCode.getAncestors(node);
  const chain = ancestors.filter((a) => !(a.type === 'BinaryExpression' && a.operator === '+'));
  return isStyleAssignment(nearestAssignment(ancestors)) || isCssValue(chain);
};

const bindingOf = (context, node) => {
  const scope = context.sourceCode.getScope(node);
  const ref = scope.references.find((r) => r.identifier === node);
  return ref ? ref.resolved : null;
};

function isFormatterRef(context, node, seen = new Set()) {
  if (!node || seen.has(node)) return false;
  seen.add(node);
  if (node.type === 'MemberExpression') return isFormatterMember(context, node);
  if (node.type !== 'Identifier') return false;
  const variable = bindingOf(context, node);
  if (!variable) return FORMATTERS.has(node.name);
  return variable.defs.some((def) => formatterDef(context, def, seen));
}

function isFormatterMember(context, node) {
  const name = node.computed ? node.property.value : node.property.name;
  if (!FORMATTERS.has(name) || node.object.type !== 'Identifier') return false;
  const variable = bindingOf(context, node.object);
  return !variable || variable.defs.some((def) => def.node.type === 'ImportNamespaceSpecifier');
}

function formatterDef(context, def, seen) {
  if (def.type === 'ImportBinding') {
    const from = def.parent.source.value;
    const name = def.node.imported ? def.node.imported.name : null;
    return FORMAT_MODULE.test(from) && FORMATTERS.has(name);
  }
  if (def.type !== 'Variable') return false;
  if (def.node.id.type === 'ObjectPattern') return isNamespaceObject(context, def.node.init);
  return isFormatterRef(context, def.node.init, seen);
}

const isNamespaceObject = (context, init) => {
  if (!init || init.type !== 'Identifier') return false;
  const variable = bindingOf(context, init);
  return !!variable && variable.defs.some((def) => def.node.type === 'ImportNamespaceSpecifier');
};

const isTaggedValue = (call) => {
  const parent = call.parent;
  if (!parent || parent.type !== 'CallExpression' || parent.callee.type !== 'Identifier') return false;
  const index = VALUE_ARG[parent.callee.name];
  return index !== undefined && parent.arguments[index] === call;
};

const isDeclarationName = (node) => {
  const parent = node.parent;
  if (!parent) return false;
  if (parent.type.startsWith('Import') || parent.type.startsWith('Export')) return true;
  if (parent.type === 'VariableDeclarator') return parent.id === node;
  if (parent.type === 'Property') return parent.key === node && !parent.computed && parent.value !== node;
  return parent.type === 'MemberExpression' && parent.property === node && !parent.computed;
};

const checkFormatter = (context, node) => {
  if (isDeclarationName(node) || !isFormatterRef(context, node)) return;
  const call = node.parent;
  if (call.type === 'CallExpression' && call.callee === node && isTaggedValue(call)) return;
  context.report({ node, messageId: 'formatter' });
};

const checkTagger = (context, node) => {
  if (node.callee.type !== 'Identifier' || !(node.callee.name in VID_ARG)) return;
  const vid = node.arguments[VID_ARG[node.callee.name]];
  const empty = !vid || (vid.type === 'Literal' && (typeof vid.value !== 'string' || vid.value.trim() === ''))
    || (vid.type === 'TemplateLiteral' && !vid.expressions.length && !vid.quasis[0].value.cooked.trim());
  if (empty) context.report({ node, messageId: 'emptyVid' });
};

const checkNumberApi = (context, node) => {
  const name = node.computed ? node.property.value : node.property.name;
  const intl = node.object.type === 'Identifier' && node.object.name === 'Intl' && name === 'NumberFormat';
  if (NUMBER_METHODS.has(name) || intl) context.report({ node, messageId: 'number' });
};

const flatten = (node) => (node.type === 'BinaryExpression' && node.operator === '+'
  ? [...flatten(node.left), ...flatten(node.right)]
  : [node.type === 'Literal' && typeof node.value === 'string' ? { text: node.value } : { expr: node }]);

const templateParts = (node) => node.quasis.flatMap((q, i) => (i < node.expressions.length
  ? [{ text: q.value.cooked ?? '' }, { expr: node.expressions[i] }] : [{ text: q.value.cooked ?? '' }]));

const textBefore = (parts, i) => parts.slice(0, i).map((p) => p.text ?? GAP).join('');

const adjacentUnit = (parts) => parts.some((part, i) => {
  const next = parts[i + 1];
  const prev = parts[i - 1];
  if (!part.expr || OPEN_STYLE.test(textBefore(parts, i))) return false;
  return (next && next.text !== undefined && UNIT_AFTER.test(next.text))
    || (prev && prev.text !== undefined && CURRENCY_BEFORE.test(prev.text));
});

const checkParts = (context, node, parts) => {
  if (styleContext(context, node)) return;
  if (adjacentUnit(parts)) { context.report({ node, messageId: 'adjacent' }); return; }
  const joined = node.type === 'TemplateLiteral' || parts.length > 1;
  if (joined && hasFigure(parts.map((p) => p.text ?? GAP).join(''))) context.report({ node, messageId: 'literal' });
};

const isChainTop = (node) => node.operator === '+' && !(node.parent.type === 'BinaryExpression' && node.parent.operator === '+');

const checkLiteral = (context, node) => {
  if (typeof node.value === 'string' && hasFigure(node.value) && !styleContext(context, node)) {
    context.report({ node, messageId: 'literal' });
  }
};

const rule = {
  meta: {
    type: 'problem',
    messages: {
      formatter: 'Call this formatter only as the value argument of fig, showFig or showFigHtml from values.js.',
      literal: 'Hand-written figure: use a non-numeric placeholder or render it through values.js.',
      adjacent: 'A value next to a unit or currency sign is a figure: format it in format.js and render it through values.js.',
      number: 'Number formatting belongs in format.js.',
      emptyVid: 'A figure needs a non-empty value ID.',
    },
    schema: [],
  },
  create(context) {
    return {
      Identifier: (node) => checkFormatter(context, node),
      MemberExpression(node) {
        checkNumberApi(context, node);
        if (isFormatterMember(context, node)) checkFormatter(context, node);
      },
      CallExpression: (node) => checkTagger(context, node),
      Literal: (node) => checkLiteral(context, node),
      TemplateLiteral: (node) => checkParts(context, node, templateParts(node)),
      BinaryExpression(node) { if (isChainTop(node)) checkParts(context, node, flatten(node)); },
    };
  },
};

export default { rules: { 'figures-through-values': rule } };
