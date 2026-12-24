import { Fragment } from "react";
import { type Inline, parseBlocks } from "@/lib/markdown-lite";

function Line({ parts }: { parts: Inline[] }) {
  return (
    <>
      {parts.map((part, index) =>
        part.bold ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: parts are static for one render
          <strong key={index}>{part.text}</strong>
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: parts are static for one render
          <Fragment key={index}>{part.text}</Fragment>
        ),
      )}
    </>
  );
}

/** Renders the shopper's text as paragraphs, bullet lists and bold. No HTML ever passes through. */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="flex flex-col gap-3">
      {parseBlocks(text).map((block, index) =>
        block.kind === "ul" ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: blocks are static for one render
          <ul key={index} className="list-disc space-y-1 pl-5">
            {block.items.map((item, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: items are static for one render
              <li key={i}>
                <Line parts={item} />
              </li>
            ))}
          </ul>
        ) : (
          // biome-ignore lint/suspicious/noArrayIndexKey: blocks are static for one render
          <p key={index}>
            {block.lines.map((line, i) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: lines are static for one render
              <Fragment key={i}>
                {i > 0 && <br />}
                <Line parts={line} />
              </Fragment>
            ))}
          </p>
        ),
      )}
    </div>
  );
}
