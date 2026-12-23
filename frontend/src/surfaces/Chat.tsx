// The assistant drawer (§11.1): the same assistant as the tile, with room for the side panel.
import { Assistant } from "../assistant/Assistant";
import { Popout } from "../components/ui";
import type { Pop } from "../state";

export function ChatPop({ pop }: { pop: Pop }) {
  return (
    <Popout title="Assistant" id={pop.id} side="right" width={860}>
      <Assistant variant="pop" initial={pop.props?.prompt} autosend={pop.props?.autosend} context={pop.props?.context} />
    </Popout>
  );
}
