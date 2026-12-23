// The AI chat tile. The log scrolls; the composer is always reachable. Controls that do
// not fit at a size move into the log or the options menu rather than being cut.
import { Assistant } from "../assistant/Assistant";
import type { BodyProps } from "./kit";

export const AIChat = ({ box }: BodyProps) => <Assistant variant="tile" height={box.h} />;
