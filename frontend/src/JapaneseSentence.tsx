import type { Token } from "./types";

interface JapaneseSentenceProps {
  japanese: string;
  tokens: Token[];
  showFurigana: boolean;
}

export function JapaneseSentence({ japanese, tokens, showFurigana }: JapaneseSentenceProps) {
  return (
    <p lang="ja" className={showFurigana ? "jp-sentence with-furigana" : "jp-sentence"}>
      {showFurigana
        ? tokens.map((token, index) =>
            token.reading ? (
              <ruby key={`${token.surface}-${index}`}>
                {token.surface}
                <rt
                  style={{
                    userSelect: "none",
                    WebkitUserSelect: "none",
                  }}
                >
                  {token.reading}
                </rt>
              </ruby>
            ) : (
              token.surface
            )
          )
        : japanese}
    </p>
  );
}
