import type { ReactNode } from "react";

// The assistant only uses **bold** and simple lists, so this stays tiny instead of
// pulling in a markdown library. Text is rendered by React, never as raw HTML.

function renderInline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((piece, index) =>
    /^\*\*[^*]+\*\*$/.test(piece) ? (
      <strong key={index} className="font-semibold">
        {piece.slice(2, -2)}
      </strong>
    ) : (
      // an unclosed ** appears for a moment while the answer is streaming
      piece.replace(/\*\*/g, "")
    )
  );
}

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*(\d+)[.)]\s+(.*)$/;

type Block =
  | { type: "text"; lines: string[] }
  | { type: "bullets"; items: string[] }
  | { type: "numbers"; start: number; items: string[] };

function toBlocks(content: string): Block[] {
  const blocks: Block[] = [];
  let afterBlank = true;

  for (const line of content.split(/\r?\n/)) {
    if (!line.trim()) {
      afterBlank = true;
      continue;
    }

    const last = blocks[blocks.length - 1];
    const bullet = BULLET.exec(line);
    const numbered = NUMBERED.exec(line);
    if (bullet) {
      if (last?.type === "bullets") last.items.push(bullet[1]);
      else blocks.push({ type: "bullets", items: [bullet[1]] });
    } else if (numbered) {
      if (last?.type === "numbers") last.items.push(numbered[2]);
      else
        blocks.push({
          type: "numbers",
          start: Number(numbered[1]),
          items: [numbered[2]],
        });
    } else if (last?.type === "text" && !afterBlank) {
      last.lines.push(line);
    } else {
      blocks.push({ type: "text", lines: [line] });
    }
    afterBlank = false;
  }

  return blocks;
}

export default function ChatMarkdown({ content }: { content: string }) {
  return (
    <div className="space-y-2 leading-relaxed">
      {toBlocks(content).map((block, index) => {
        if (block.type === "text") {
          return (
            <p key={index} className="whitespace-pre-wrap">
              {renderInline(block.lines.join("\n"))}
            </p>
          );
        }

        const items = block.items.map((item, itemIndex) => (
          <li key={itemIndex}>{renderInline(item)}</li>
        ));
        return block.type === "bullets" ? (
          <ul key={index} className="list-disc space-y-1 pl-5">
            {items}
          </ul>
        ) : (
          <ol key={index} start={block.start} className="list-decimal space-y-1 pl-5">
            {items}
          </ol>
        );
      })}
    </div>
  );
}
