import type { Model, ModelPriceInfo, Snapshot } from "./types";

export function automaticPrice(
  model: Model,
  price: ModelPriceInfo | undefined,
) {
  return model.input_price === null &&
    model.output_price === null &&
    price?.status === "ok"
    ? { ...model, input_price: price.input, output_price: price.output }
    : model;
}

export function pricedModels(state: Snapshot): Model[] {
  return state.config.connections.flatMap((connection) =>
    connection.models.map((model) =>
      automaticPrice(model, state.prices.models[model.id]),
    ),
  );
}
