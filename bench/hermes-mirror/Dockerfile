# The official Hermes image plus what a Claude subscription needs. No configuration, no login:
# bench.py passes both when the container starts.
FROM nousresearch/hermes-agent:v1.0.8@sha256:9e2becbb852d515be0261ae813bffbfc5bd0389446e90e7518f93b4d58be90a0

ARG CLAUDE_CODE_VERSION=2.1.358
ARG CLAUDE_PLUGIN_SHA=4ee5f2e99f354acd93753763439c268fa40af808

RUN npm install --prefix /opt/claude --no-audit --no-fund "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && node /opt/claude/node_modules/@anthropic-ai/claude-code/install.cjs \
 && git init -q /tmp/plugins \
 && git -C /tmp/plugins fetch -q --depth 1 https://github.com/NousResearch/hermes-official-plugins "${CLAUDE_PLUGIN_SHA}" \
 && mkdir -p /opt/mirror/plugins/claude-subscription-directsdk-experimental \
 && git -C /tmp/plugins archive FETCH_HEAD:claude-subscription-directsdk | tar -x -C /opt/mirror/plugins/claude-subscription-directsdk-experimental \
 && rm -rf /tmp/plugins

ENV CLAUDE_SUBSCRIPTION_DIRECTSDK_COMMAND=/opt/claude/node_modules/.bin/claude DISABLE_AUTOUPDATER=1
