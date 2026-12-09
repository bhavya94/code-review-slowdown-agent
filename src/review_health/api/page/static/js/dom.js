// Node builders. Every string goes in as a text node or an attribute value, so no text from the API is ever parsed
// as markup: the report's prose comes from a model.

const SVG_NS = "http://www.w3.org/2000/svg"; // a namespace name, not a request

function fill(node, attrs, children) {
  for (const [name, value] of Object.entries(attrs)) {
    if (name === "on") {
      for (const [event, handler] of Object.entries(value)) node.addEventListener(event, handler);
    } else if (value !== null && value !== undefined && value !== false) {
      node.setAttribute(name, value === true ? "" : String(value));
    }
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false) node.append(child); // a string becomes a text node
  }
  return node;
}

/** An HTML element: `el("p", {class: "quiet"}, "text", otherNode)`. `on` maps event names to handlers. */
export function el(tag, attrs = {}, ...children) {
  return fill(document.createElement(tag), attrs, children);
}

/** An SVG element, built the same way. */
export function svg(tag, attrs = {}, ...children) {
  return fill(document.createElementNS(SVG_NS, tag), attrs, children);
}

/** Show `children` in `node`, in place of what it held. */
export function show(node, ...children) {
  const kept = children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false);
  node.replaceChildren(...kept);
}
