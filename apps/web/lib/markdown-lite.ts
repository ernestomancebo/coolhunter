/** The small slice of markdown the shopper writes: paragraphs, "- " lists and **bold**. */
export type Inline = { text: string; bold: boolean };
export type Block = { kind: "p"; lines: Inline[][] } | { kind: "ul"; items: Inline[][] };

export function parseInline(line: string): Inline[] {
  return line
    .split(/\*\*(.+?)\*\*/g)
    .map((text, index) => ({ text, bold: index % 2 === 1 }))
    .filter((part) => part.text !== "");
}

const BULLET = /^\s*[-*•]\s+(.*)$/;

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  for (const raw of text.replace(/\r\n/g, "\n").split("\n")) {
    const line = raw.trimEnd();
    if (line.trim() === "") {
      blocks.push({ kind: "p", lines: [] });
      continue;
    }
    const bullet = BULLET.exec(line);
    const last = blocks.at(-1);
    if (bullet) {
      const item = parseInline(bullet[1] ?? "");
      if (last?.kind === "ul") last.items.push(item);
      else blocks.push({ kind: "ul", items: [item] });
    } else if (last?.kind === "p") {
      last.lines.push(parseInline(line));
    } else {
      blocks.push({ kind: "p", lines: [parseInline(line)] });
    }
  }
  return blocks.filter((block) => (block.kind === "ul" ? true : block.lines.length > 0));
}
