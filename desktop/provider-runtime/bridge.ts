// One request per process. Secrets only enter through private stdin.
import { logger } from "@oh-my-pi/pi-utils";
import type { FetchImpl, SimpleStreamOptions } from "@oh-my-pi/pi-ai/types";
logger.setTransports({ console: false, file: false });

const metadata: {
  model: string | null;
  model_conflict: boolean;
  usage: Record<string, unknown>;
  status: number | null;
} = { model: null, model_conflict: false, usage: {}, status: null };
function emit(value: string | Uint8Array) {
  const bytes = Buffer.from(value);
  for (let i = 0; i < bytes.length; i += 49152) {
    process.stdout.write(
      JSON.stringify({
        chunk: bytes.subarray(i, i + 49152).toString("base64"),
      }) + "\n",
    );
  }
}
function observeWire(data: string) {
  try {
    const event = JSON.parse(data);
    for (const observed of [event, event.response, event.message]) {
      if (typeof observed?.model !== "string") continue;
      const model = observed.model;
      if (!/^[A-Za-z0-9_./:@+-]{1,256}$/.test(model)) {
        metadata.model_conflict = true;
      } else if (metadata.model === null) {
        metadata.model = model;
      } else if (metadata.model !== model) {
        metadata.model_conflict = true;
      }
    }
    const value = event.response ?? event.message ?? event;
    const usage = value.usage;
    if (!usage || typeof usage !== "object") return;
    for (const key of [
      "input_tokens",
      "output_tokens",
      "prompt_tokens",
      "completion_tokens",
      "total_tokens",
      "cache_creation_input_tokens",
      "cache_read_input_tokens",
    ]) {
      if (Number.isSafeInteger(usage[key]) && usage[key] >= 0 && usage[key] <= 1e12)
        metadata.usage[key] = usage[key];
    }
    for (const [key, child] of [
      ["input_tokens_details", "cached_tokens"],
      ["prompt_tokens_details", "cached_tokens"],
      ["output_tokens_details", "reasoning_tokens"],
      ["completion_tokens_details", "reasoning_tokens"],
    ]) {
      const number = usage[key]?.[child];
      if (Number.isSafeInteger(number) && number >= 0 && number <= 1e12)
        metadata.usage[key] = { [child]: number };
    }
  } catch {
    /* Non-JSON SSE markers carry no observations. */
  }
}

let began = false;
let transmittedEffort: string | undefined;
let sse = false; // native Codex SSE already started
function head(status: number, type = "application/json") {
  began = true;
  process.stdout.write(
    JSON.stringify({
      status,
      type,
      ...(status === 200 && transmittedEffort ? { effort: transmittedEffort } : {}),
    }) + "\n",
  );
}
function fail() {
  if (!began) head(502);
  emit('{"error":{"type":"pi_ai_error","message":"Provider request failed."}}');
}

class UnsupportedInput extends Error {}
class EffortRefused extends Error {}

type ObjectValue = Record<string, unknown>;
function object(value: unknown): value is ObjectValue {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function fields(value: unknown, keys: string[]): value is ObjectValue {
  return object(value) && Object.keys(value).every((key) => keys.includes(key));
}
function list(value: unknown, valid: (item: unknown) => boolean): boolean {
  return Array.isArray(value) && value.every(valid);
}
function cache(value: ObjectValue, codex: boolean): boolean {
  if (!("cache_control" in value)) return true;
  const cc = value.cache_control;
  // Codex caches prefixes automatically; no explicit breakpoint is forwarded.
  return (
    codex &&
    fields(cc, ["type", "ttl"]) &&
    cc.type === "ephemeral" &&
    (!("ttl" in cc) || cc.ttl === "5m")
  );
}
function text(value: unknown, types: string[], codex = false): boolean {
  return (
    fields(value, ["type", "text", "annotations", ...(codex ? ["cache_control"] : [])]) &&
    cache(value, codex) &&
    types.includes(String(value.type)) &&
    typeof value.text === "string" &&
    (value.annotations === undefined ||
      (Array.isArray(value.annotations) && value.annotations.length === 0))
  );
}
function imageDataUrl(value: unknown): boolean {
  if (typeof value !== "string") return false;
  const match = /^data:image\/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/]+={0,2})$/.exec(value);
  if (!match || match[2].length % 4 !== 0) return false;
  const bytes = Buffer.from(match[2], "base64");
  if (!bytes.length || bytes.toString("base64") !== match[2]) return false;
  const hex = bytes.subarray(0, 12).toString("hex");
  return match[1] === "png"
    ? hex.startsWith("89504e470d0a1a0a")
    : match[1] === "jpeg"
      ? hex.startsWith("ffd8ff")
      : match[1] === "gif"
        ? hex.startsWith("474946383761") || hex.startsWith("474946383961")
        : hex.startsWith("52494646") && hex.slice(16, 24) === "57454250";
}
function imagePart(part: unknown, protocol: "chat" | "responses"): boolean {
  if (protocol === "chat")
    return (
      fields(part, ["type", "image_url"]) &&
      part.type === "image_url" &&
      fields(part.image_url, ["url", "detail"]) &&
      imageDataUrl(part.image_url.url) &&
      (part.image_url.detail === undefined || part.image_url.detail === "auto")
    );
  return (
    fields(part, ["type", "image_url", "detail"]) &&
    part.type === "input_image" &&
    imageDataUrl(part.image_url) &&
    (part.detail === undefined || part.detail === "auto")
  );
}
function content(
  value: unknown,
  types: string[],
  codex = false,
  images?: "chat" | "responses",
): boolean {
  return (
    typeof value === "string" ||
    list(value, (part) => text(part, types, codex) || (!!images && imagePart(part, images)))
  );
}

function nativeImagesQualified(input: unknown): boolean {
  if (!Array.isArray(input)) return true;
  return input.every((item) => {
    if (!object(item)) return true;
    const parts = Array.isArray(item.content) ? item.content : [];
    return parts.every(
      (part) => !object(part) || part.type !== "input_image" || imagePart(part, "responses"),
    );
  });
}

// Only the single-provider, no-fallback, zero-price Chat contract is qualified.
// Keep it outside parseRequest: the generic SDK parser drops this extension.
function qualifiedProvider(value: unknown): boolean {
  return (
    fields(value, ["only", "allow_fallbacks", "max_price"]) &&
    Array.isArray(value.only) &&
    value.only.length === 1 &&
    typeof value.only[0] === "string" &&
    value.only[0].length > 0 &&
    value.only[0].length <= 128 &&
    !/[^a-z0-9._/-]/.test(value.only[0]) &&
    value.allow_fallbacks === false &&
    fields(value.max_price, ["prompt", "completion"]) &&
    value.max_price.prompt === 0 &&
    value.max_price.completion === 0
  );
}

// Validate wire envelopes, not arbitrary JSON inside arguments/parameter schemas.
// The upstream parsers intentionally accept/flatten more variants than this
// text/function-only transport qualifies. Never let that become silent success.
function qualifiedInput(protocol: string, body: ObjectValue, codex: boolean): boolean {
  if (protocol === "anthropic") {
    if (
      body.thinking !== undefined &&
      !(
        fields(body.thinking, ["type", "display"]) &&
        ((body.thinking.type === "adaptive" &&
          (!("display" in body.thinking) ||
            ["updates", "summarized"].includes(String(body.thinking.display)))) ||
          (body.thinking.type === "disabled" && !("display" in body.thinking)))
      )
    )
      return false;
    if (
      body.output_config !== undefined &&
      !(
        fields(body.output_config, ["effort"]) &&
        ["low", "medium", "high", "xhigh", "max"].includes(String(body.output_config.effort))
      )
    )
      return false;
    if (
      body.context_management !== undefined &&
      !(
        fields(body.context_management, ["edits"]) &&
        list(
          body.context_management.edits,
          (edit) =>
            fields(edit, ["type", "keep"]) &&
            edit.type === "clear_thinking_20251015" &&
            edit.keep === "all",
        )
      )
    )
      return false;
    if (
      body.metadata !== undefined &&
      !(
        fields(body.metadata, ["user_id"]) &&
        (!("user_id" in body.metadata) || typeof body.metadata.user_id === "string")
      )
    )
      return false;
  }
  if (
    body.tools !== undefined &&
    !list(body.tools, (tool) => {
      if (protocol === "chat")
        return (
          fields(tool, ["type", "function"]) &&
          tool.type === "function" &&
          fields(tool.function, ["name", "description", "parameters", "strict"]) &&
          (!("strict" in tool.function) || tool.function.strict === false)
        );
      if (protocol === "responses")
        return (
          fields(tool, ["type", "name", "description", "parameters", "strict"]) &&
          tool.type === "function"
        );
      return (
        fields(tool, [
          "name",
          "description",
          "input_schema",
          "defer_loading",
          ...(codex ? ["cache_control"] : []),
        ]) &&
        (!("defer_loading" in tool) || typeof tool.defer_loading === "boolean") &&
        cache(tool, codex)
      );
    })
  )
    return false;

  const choice = body.tool_choice;
  if (choice !== undefined) {
    if (protocol === "anthropic") {
      if (
        !fields(choice, ["type", "name"]) ||
        !["auto", "any", "none", "tool"].includes(String(choice.type)) ||
        (choice.type === "tool" ? typeof choice.name !== "string" : "name" in choice)
      )
        return false;
      if (
        choice.type === "tool" &&
        Array.isArray(body.tools) &&
        body.tools.some(
          (tool) => object(tool) && tool.name === choice.name && tool.defer_loading === true,
        )
      )
        return false;
    } else if (typeof choice === "string") {
      if (!["auto", "none", "required"].includes(choice)) return false;
    } else if (protocol === "responses") {
      if (
        !fields(choice, ["type", "name"]) ||
        choice.type !== "function" ||
        typeof choice.name !== "string"
      )
        return false;
    } else if (
      !(
        (fields(choice, ["type", "function"]) &&
          choice.type === "function" &&
          fields(choice.function, ["name"]) &&
          typeof choice.function.name === "string") ||
        (fields(choice, ["type", "name"]) &&
          choice.type === "tool" &&
          typeof choice.name === "string")
      )
    )
      return false;
  }

  if (protocol === "responses") {
    if (typeof body.input === "string") return true;
    return list(body.input, (item) => {
      if (!object(item)) return false;
      if (item.type === "function_call")
        return (
          fields(item, ["type", "id", "call_id", "name", "arguments", "status"]) &&
          typeof item.arguments === "string"
        );
      if (item.type === "function_call_output")
        return (
          fields(item, ["type", "id", "call_id", "output", "status"]) &&
          content(item.output, ["text", "input_text"])
        );
      return (
        fields(item, ["type", "role", "content", "id", "status"]) &&
        (item.type === undefined || item.type === "message") &&
        ["system", "developer", "user", "assistant"].includes(String(item.role)) &&
        content(
          item.content,
          item.role === "assistant" ? ["text", "output_text"] : ["text", "input_text"],
          false,
          item.role === "user" ? "responses" : undefined,
        )
      );
    });
  }
  if (protocol === "chat") {
    return list(body.messages, (message) => {
      if (
        !fields(message, [
          "role",
          "content",
          "tool_calls",
          "tool_call_id",
          "name",
          "reasoning_content",
        ]) ||
        ("reasoning_content" in message &&
          (message.role !== "assistant" ||
            (message.reasoning_content !== null &&
              typeof message.reasoning_content !== "string"))) ||
        !["system", "developer", "user", "assistant", "tool"].includes(String(message.role)) ||
        !(
          content(message.content, ["text"], false, message.role === "user" ? "chat" : undefined) ||
          (message.role === "assistant" && message.content == null)
        )
      )
        return false;
      if (message.tool_calls === undefined) return true;
      return (
        message.role === "assistant" &&
        list(
          message.tool_calls,
          (call) =>
            fields(call, ["id", "type", "function"]) &&
            call.type === "function" &&
            fields(call.function, ["name", "arguments"]) &&
            typeof call.function.arguments === "string",
        )
      );
    });
  }
  if (body.system !== undefined && !content(body.system, ["text"], codex)) return false;
  return list(body.messages, (message) => {
    if (
      !fields(message, ["role", "content"]) ||
      !["user", "assistant", "system"].includes(String(message.role))
    )
      return false;
    if (typeof message.content === "string") return true;
    return list(message.content, (block) => {
      if (text(block, ["text"], codex)) return true;
      if (!object(block)) return false;
      // Clients echo the thinking this bridge streamed; pi-ai replays its signature as-is.
      if (message.role === "assistant" && block.type === "thinking")
        return (
          fields(block, ["type", "thinking", "signature"]) &&
          typeof block.thinking === "string" &&
          (!("signature" in block) || typeof block.signature === "string")
        );
      if (message.role === "assistant" && block.type === "redacted_thinking")
        return fields(block, ["type", "data"]) && typeof block.data === "string";
      if (message.role === "assistant" && block.type === "tool_use")
        return (
          fields(block, ["type", "id", "name", "input", ...(codex ? ["cache_control"] : [])]) &&
          cache(block, codex) &&
          object(block.input)
        );
      if (message.role === "user" && block.type === "tool_result")
        return (
          fields(block, [
            "type",
            "tool_use_id",
            "content",
            "is_error",
            ...(codex ? ["cache_control"] : []),
          ]) &&
          cache(block, codex) &&
          (block.content === undefined || content(block.content, ["text"], codex))
        );
      return false;
    });
  });
}

let control = false;
try {
  const request = JSON.parse(await Bun.stdin.text());
  if (request.action) {
    control = true;
    const { subscriptionAction } = await import("./subscriptions");
    await subscriptionAction(request);
  } else {
    const { protocol, url, key, body } = request;
    const codex = request.subscription === "codex";
    if (request.subscription && !codex) throw new Error();
    // The gateway's validated client session. Codex keys prompt-cache affinity on it.
    const session = request.session;
    if (
      session !== undefined &&
      !(
        typeof session === "string" &&
        /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(session)
      )
    )
      throw new Error();
    if (codex && (url !== "https://chatgpt.com/backend-api/codex" || !key)) throw new Error();
    const formats = {
      responses: await import("@oh-my-pi/pi-ai/providers/openai-responses-server"),
      chat: await import("@oh-my-pi/pi-ai/providers/openai-chat-server"),
      anthropic: await import("@oh-my-pi/pi-ai/providers/anthropic-messages-server"),
    };
    const format = formats[protocol as keyof typeof formats];
    if (!format) throw new Error();
    // Only fields explicitly carried by this bridge may pass. Fail closed rather
    // than let a format parser silently discard a client instruction.
    const allowed = {
      responses: [
        "model",
        "input",
        "instructions",
        "stream",
        "tools",
        "tool_choice",
        "max_output_tokens",
        "temperature",
        "top_p",
        "reasoning",
        "store",
      ],
      chat: [
        "model",
        "messages",
        "stream",
        "tools",
        "tool_choice",
        "max_tokens",
        "max_completion_tokens",
        "temperature",
        "top_p",
        "stop",
        "reasoning_effort",
        "stream_options",
        "provider",
        "store",
      ],
      anthropic: [
        "model",
        "messages",
        "system",
        "stream",
        "tools",
        "tool_choice",
        "max_tokens",
        "temperature",
        "top_p",
        "top_k",
        "stop_sequences",
        "thinking",
        "output_config",
        "context_management",
        "metadata",
      ],
    }[protocol as "responses" | "chat" | "anthropic"];
    // Native Codex streaming: the client body is the wire body. Never parsed or pruned.
    const native = codex && protocol === "responses" && object(body) && body.stream === true;
    const nativeValid =
      native &&
      body.store === false &&
      typeof body.model === "string" &&
      body.model.length > 0 &&
      (typeof body.input === "string" || Array.isArray(body.input));
    const unsupportedReasoning =
      body.reasoning && Object.keys(body.reasoning).some((k) => k !== "effort");
    const unsupportedStreamOptions =
      body.stream_options && Object.keys(body.stream_options).some((k) => k !== "include_usage");
    if (
      native
        ? !nativeValid || !nativeImagesQualified(body.input)
        : Object.keys(body).some((k) => !allowed.includes(k)) ||
          ("store" in body && body.store !== false) ||
          unsupportedReasoning ||
          unsupportedStreamOptions ||
          ("provider" in body && !qualifiedProvider(body.provider)) ||
          !qualifiedInput(protocol, body, codex)
    ) {
      head(400);
      emit(
        '{"error":{"type":"unsupported_pi_ai_option","message":"Request option is not supported by this transport."}}',
      );
    } else {
      // Deferred tools are not loaded. Metadata is a client identifier, never exported.
      const parseBody =
        protocol === "anthropic" && Array.isArray(body.tools)
          ? {
              ...body,
              tools: body.tools.filter((tool: ObjectValue) => tool.defer_loading !== true),
            }
          : body;
      const nonStrict = new Set<string>(
        protocol === "chat" && Array.isArray(body.tools)
          ? body.tools
              .filter((tool: { function: { strict?: boolean } }) => tool.function.strict === false)
              .map((tool: { function: { name: string } }) => tool.function.name)
          : [],
      );
      const parsed: ReturnType<typeof format.parseRequest> = native
        ? {
            modelId: body.model as string,
            context: { messages: [] },
            options: {},
            stream: true,
          }
        : (() => {
            try {
              return format.parseRequest(parseBody, new Headers());
            } catch {
              throw new UnsupportedInput();
            }
          })();
      for (const tool of parsed.context.tools ?? []) {
        if (nonStrict.has(tool.name)) tool.strict = false;
      }
      const { buildModel } = await import("@oh-my-pi/pi-catalog/build");
      const { streamSimple } = await import("@oh-my-pi/pi-ai/stream");
      const api = {
        responses: "openai-responses",
        chat: "openai-completions",
        anthropic: "anthropic-messages",
      }[protocol as "responses" | "chat" | "anthropic"];
      const requestedEffort =
        protocol === "chat"
          ? body.reasoning_effort
          : protocol === "responses"
            ? body.reasoning?.effort
            : body.output_config?.effort;
      const model = buildModel({
        id: body.model,
        name: body.model,
        api: codex ? "openai-codex-responses" : api,
        provider: codex ? "openai-codex" : protocol === "anthropic" ? "anthropic" : "openai",
        baseUrl: url,
        reasoning: !!parsed.options.reasoning || (codex && requestedEffort != null),
        input: ["text", "image"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        contextWindow: 32000,
        maxTokens: 32000,
        // Chat clients echo the model's own reasoning_content; replay it instead of dropping it.
        ...(!codex && protocol === "chat" ? { compat: { replayReasoningContent: true } } : {}),
      } as Parameters<typeof buildModel>[0]);
      // Refuse an effort the Codex catalog says this model does not take, instead of a
      // generic provider failure. A model the catalog does not know is left to the backend.
      if (codex && requestedEffort != null) {
        const { getSupportedEfforts, clampThinkingLevelForModel } = await import(
          "@oh-my-pi/pi-catalog/model-thinking"
        );
        const efforts = getSupportedEfforts(model);
        if (efforts.length && !efforts.includes(requestedEffort as never)) {
          if (request.clamp_effort === true) {
            const clamped = clampThinkingLevelForModel(model, requestedEffort as never);
            if (!clamped) throw new UnsupportedInput();
            if (protocol === "chat") body.reasoning_effort = clamped;
            else if (protocol === "responses") body.reasoning.effort = clamped;
            else body.output_config.effort = clamped;
            parsed.options.reasoning = clamped;
            transmittedEffort = clamped;
          } else {
            head(400);
            emit('{"error":{"type":"unsupported_effort"}}');
            throw new EffortRefused();
          }
        }
      }
      if (codex && protocol === "anthropic") {
        // An Anthropic client echoes the Codex reasoning this bridge streamed as a thinking
        // signature. pi-ai stamps the turn as Anthropic and would demote it to plain text;
        // a turn carrying a Codex reasoning item is this subscription's own turn.
        const codexItem = (signature: unknown) => {
          try {
            const item = JSON.parse(signature as string);
            return item?.type === "reasoning" && typeof item.encrypted_content === "string";
          } catch {
            return false;
          }
        };
        for (const message of parsed.context.messages) {
          if (
            message.role === "assistant" &&
            message.content.some((c) => c.type === "thinking" && codexItem(c.thinkingSignature))
          )
            Object.assign(message, { api: model.api, provider: model.provider, model: model.id });
        }
      }
      const endpoint =
        url +
        (codex
          ? "/responses"
          : {
              responses: "/responses",
              chat: "/chat/completions",
              anthropic: "/messages",
            }[protocol as "responses" | "chat" | "anthropic"]);
      let fetched = false;
      // Every retry/fallback is denied at the actual network boundary. No redirects,
      // ambient auth, proxy env, alternate URL, or second inference request.
      const guardedFetch: FetchImpl = async (input, init) => {
        const target = input instanceof Request ? input.url : String(input);
        if (fetched || target !== endpoint) throw new Error("pi_ai_network_policy");
        if (
          body.store === false &&
          (typeof init?.body !== "string" || JSON.parse(init.body).store !== false)
        )
          throw new UnsupportedInput();
        fetched = true;
        const headers = new Headers(
          init?.headers ?? (input instanceof Request ? input.headers : undefined),
        );
        // The SDK's fixed Codex CLI version is not our client version. Do not send
        // a stale assertion (or claim a newer CLI); the backend handles no version.
        if (codex) headers.delete("version");
        if (!key) {
          headers.delete("authorization");
          headers.delete("x-api-key");
        }
        const response = await fetch(input, {
          ...init,
          headers,
          redirect: "manual",
        });
        metadata.status = response.status;
        return response;
      };
      const o = parsed.options;
      const abort = new AbortController();
      let nativeFailed = false;
      let nativeCompleted: string | null = null;
      const options: SimpleStreamOptions = {
        signal: abort.signal,
        preferWebsockets: false,
        apiKey: key || "omr-no-auth",
        fetch: guardedFetch,
        codexSseMaxAttempts: 1,
        onSseEvent: native
          ? (event) => {
              if (nativeFailed) return;
              try {
                const value = JSON.parse(event.data);
                if (
                  !object(value) ||
                  typeof value.type !== "string" ||
                  !/^[a-zA-Z0-9_.]+$/.test(value.type) ||
                  (event.event && event.event !== value.type) ||
                  (!sse && value.type !== "response.created") ||
                  (sse && value.type === "response.created") ||
                  nativeCompleted ||
                  [
                    value,
                    value.response,
                    value.item,
                    ...(object(value.response) && Array.isArray(value.response.output)
                      ? value.response.output
                      : []),
                  ].some(
                    (envelope) =>
                      object(envelope) &&
                      (envelope.error != null ||
                        ["failed", "cancelled", "incomplete"].includes(String(envelope.status))),
                  ) ||
                  [
                    "error",
                    "response.failed",
                    "response.incomplete",
                    "response.cancelled",
                  ].includes(value.type)
                )
                  throw new Error();
                if (value.type === "response.created" || value.type === "response.completed") {
                  const response = value.response;
                  if (
                    !object(response) ||
                    typeof response.id !== "string" ||
                    !response.id ||
                    !Array.isArray(response.output) ||
                    response.status !==
                      (value.type === "response.created" ? "in_progress" : "completed")
                  )
                    throw new Error();
                }
                observeWire(event.data);
                if (!began) head(200, "text/event-stream");
                sse = true;
                const packet = `event: ${value.type}\ndata: ${JSON.stringify(value)}\n\n`;
                if (value.type === "response.completed") nativeCompleted = packet;
                else emit(packet);
              } catch {
                // pi-utils catches observer exceptions, so latch failure explicitly.
                nativeFailed = true;
                abort.abort();
              }
            }
          : (event) => observeWire(event.data),
        maxRetryDelayMs: 0,
        // Codex only: session headers, and prompt_cache_key on analyzed requests.
        sessionId: codex ? session : undefined,
        cacheRetention: codex && session ? "short" : "none",
        // This public hook runs after SDK request conversion, before serialization.
        onPayload: native
          ? () => body
          : body.provider === undefined && body.store === undefined && nonStrict.size === 0
            ? undefined
            : (payload) => {
                if (!object(payload)) throw new UnsupportedInput();
                if (body.provider !== undefined) payload.provider = body.provider;
                if (body.store === false) payload.store = false;
                if (nonStrict.size && Array.isArray(payload.tools)) {
                  for (const tool of payload.tools) {
                    if (!object(tool)) continue;
                    const fn = object(tool.function) ? tool.function : tool;
                    if (typeof fn.name === "string" && nonStrict.has(fn.name)) fn.strict = false;
                  }
                }
                return payload;
              },
        maxTokens: o.maxOutputTokens,
        temperature: o.temperature,
        topP: o.topP,
        topK: o.topK,
        stopSequences: o.stopSequences,
        reasoning: o.reasoning,
        disableReasoning: o.forceReasoningOff ?? o.disableReasoning,
        toolChoice:
          o.toolChoice && typeof o.toolChoice === "object" && !("type" in o.toolChoice)
            ? { type: "tool", name: o.toolChoice.name }
            : o.toolChoice,
      };
      const events = streamSimple(model, parsed.context, options);
      if (native) {
        const message = await events.result();
        if (
          nativeFailed ||
          !nativeCompleted ||
          message.stopReason === "error" ||
          message.stopReason === "aborted"
        )
          throw new Error();
        emit(nativeCompleted);
      } else if (parsed.stream) {
        // Prime the adapter before emitting HTTP success. Failures never carry raw
        // provider bodies through pi-ai's error encoder.
        const iterator = events[Symbol.asyncIterator]();
        const first = await iterator.next();
        if (first.done || first.value.type === "error") throw new Error();
        head(200, "text/event-stream");
        const safeEvents = {
          async *[Symbol.asyncIterator]() {
            yield first.value;
            for (;;) {
              const next = await iterator.next();
              if (next.done) return;
              if (next.value.type === "error") throw new Error("pi_ai_error");
              yield next.value;
            }
          },
        };
        try {
          const response = format.encodeStream(safeEvents as never, model.id, parsed.options);
          for await (const chunk of response) emit(chunk);
        } catch {
          emit(
            'event: error\ndata: {"type":"error","error":{"type":"pi_ai_error","message":"Provider stream failed."}}\n\n',
          );
        }
      } else {
        const message = await events.result();
        if (message.stopReason === "error" || message.stopReason === "aborted") throw new Error();
        head(200);
        emit(JSON.stringify(format.encodeResponse(message, model.id)));
      }
    }
  }
} catch (error) {
  if (error instanceof EffortRefused) {
    // The explicit 400 has already been emitted.
  } else if (control) {
    process.stdout.write('{"error":"subscription_failed"}\n');
    process.exitCode = 1;
  } else if (error instanceof UnsupportedInput && !began) {
    head(400);
    emit(
      '{"error":{"type":"unsupported_pi_ai_option","message":"Request option is not supported by this transport."}}',
    );
  } else if (sse) {
    emit(
      'event: error\ndata: {"type":"error","error":{"type":"pi_ai_error","message":"Provider stream failed."}}\n\n',
    );
  } else fail();
} finally {
  if (!control) process.stdout.write(JSON.stringify({ metadata }) + "\n");
}
