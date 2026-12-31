const chatModels = [
  "claude-haiku-5-5",
  "claude-sonnet-5-6",
  "claude-opus-5-6",
  "claude-haiku-5-4",
  "claude-sonnet-5-5",
  "claude-opus-5-5",
];
const engineModels = [
  "gpt-6-luna",
  "gpt-6.1-terra",
  "gpt-6.1-sol",
  "gpt-6-terra",
  "gemini-4-flash",
  "gemini-4-pro",
];
const scores = (count, multiplier) =>
  Array.from(
    { length: count },
    (_, i) => Math.round((0.01 + (((i * multiplier) % count) / (count - 1)) * 0.74) * 1000) / 1000,
  );
export const settings = {
  chat: {
    supported: true,
    reason: null,
    revision: "fiction-chat-1",
    can_undo: true,
    values: {
      levels: [
        { name: "haiku", model: chatModels[0], effort: "low" },
        { name: "sonnet", model: chatModels[1], effort: "medium" },
        { name: "opus", model: chatModels[2], effort: null },
      ],
      thresholds: [0.2, 0.625],
    },
    models: chatModels,
    efforts: [null, "none", "low", "medium", "high", "xhigh", "max"],
    presets: [
      { id: "economy", thresholds: [0.35, 0.75] },
      { id: "balanced", thresholds: [0.2, 0.625] },
      { id: "quality", thresholds: [0.1, 0.45] },
    ],
    scores: scores(120, 37),
  },
  engine: {
    supported: true,
    reason: null,
    revision: "fiction-engine-1",
    can_undo: false,
    values: {
      levels: engineModels.slice(0, 3).map((model) => ({ model })),
      thresholds: [0.2, 0.625],
      reasoning_effort: "harness",
    },
    models: engineModels,
    scores: scores(200, 73),
    pending: false,
    busy: false,
  },
  picker: {
    supported: true,
    revision: "fiction-picker-1",
    can_undo: false,
    values: { default_mode: "economy" },
  },
  plugin: {
    supported: true,
    revision: "fiction-plugin-1",
    can_undo: false,
    values: { enabled: true, providers: "anthropic, openai", log_selection: true },
  },
};
