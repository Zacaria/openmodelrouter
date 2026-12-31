// The gateway event carries OMR's selection or receipt model.
import { CHAT_OVERLAY_AREA, useChatOverlay } from "@hermes/plugin-sdk";
import { useSyncExternalStore } from "react";
import { jsx } from "react/jsx-runtime";

export function registerLabel(ctx) {
  const selections = new Map();
  const listeners = new Set();
  ctx.onEvent("plugin.omr-decide.selection", (event) => {
    const sid = event.session_id;
    const { model, effort } = event.payload || {};
    if (!sid || (model !== null && typeof model !== "string")) return;
    if (model === null) selections.delete(sid);
    else {
      selections.delete(sid);
      selections.set(sid, effort == null ? model : `${model} · ${effort}`);
      if (selections.size > 256) selections.delete(selections.keys().next().value);
    }
    for (const listener of listeners) listener();
  });
  const subscribe = (listener) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
  function Label() {
    const { sessionId, composer } = useChatOverlay(24);
    const text = useSyncExternalStore(
      subscribe,
      () => selections.get(sessionId) || "",
      () => "",
    );
    return text
      ? jsx("span", {
          className: "text-xs text-(--ui-text-tertiary)",
          style: {
            position: "absolute",
            top: Math.max(0, composer.top - 22),
            left: composer.left + 8,
            maxWidth: composer.width - 16,
            overflow: "hidden",
            textOverflow: "ellipsis",
            whiteSpace: "nowrap",
          },
          children: text,
        })
      : null;
  }
  ctx.register({ id: "selection", area: CHAT_OVERLAY_AREA, render: Label });
}
