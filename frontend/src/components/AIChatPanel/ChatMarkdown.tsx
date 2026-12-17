import type { ReactNode } from "react";

// The assistant only uses **bold** and simple lists, so this stays tiny instead of
// pulling in a markdown library. Text is rendered by React, never as raw HTML.
//
// When `places` are given, each place's card (made by `renderPlace`) is shown right
// under the line or list item that first names it. Places no line names go at the end.

interface NamedPlace {
  id: number;
  name: string;
}

interface ChatMarkdownProps<P extends NamedPlace> {
  content: string;
  places?: P[];
  renderPlace?: (place: P) => ReactNode;
}

/** Lowercase, no accents, letters and digits only: the backend's normalize(). */
export function normalizeName(text: string): string {
  return text
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

function mentions(line: string, name: string): boolean {
  const target = normalizeName(name);
  return target !== "" && ` ${normalizeName(line)} `.includes(` ${target} `);
}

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

export default function ChatMarkdown<P extends NamedPlace>({
  content,
  places = [],
  renderPlace,
}: ChatMarkdownProps<P>) {
  const unplaced = renderPlace ? [...places] : [];

  // the cards for the places this text names first (each place is shown once)
  const cardsFor = (text: string): ReactNode => {
    const named = unplaced.filter((place) => mentions(text, place.name));
    if (named.length === 0 || !renderPlace) return null;
    for (const place of named) unplaced.splice(unplaced.indexOf(place), 1);
    return (
      <div className="mt-1.5 flex flex-wrap gap-2">
        {named.map((place) => (
          <div key={place.id} className="max-w-full">
            {renderPlace(place)}
          </div>
        ))}
      </div>
    );
  };

  const blocks = toBlocks(content).map((block, index) => {
    if (block.type === "text") {
      const text = block.lines.join("\n");
      return (
        <div key={index}>
          <p className="whitespace-pre-wrap">{renderInline(text)}</p>
          {cardsFor(text)}
        </div>
      );
    }

    const items = block.items.map((item, itemIndex) => (
      <li key={itemIndex}>
        {renderInline(item)}
        {cardsFor(item)}
      </li>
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
  });

  return (
    <div className="space-y-2 leading-relaxed">
      {blocks}
      {renderPlace && unplaced.length > 0 && (
        <div className="flex flex-wrap gap-2 pt-1">
          {unplaced.map((place) => (
            <div key={place.id} className="max-w-full">
              {renderPlace(place)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
