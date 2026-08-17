# Codex Desktop proof of concept

## Supported direction

Keep the 1.0 reader as the production path: a local service and ordinary browser tab. Current
OpenAI documentation says plugins are available in Codex in the ChatGPT desktop app, and plugins
may combine Skills, MCP tools, and optional UI. The optional UI runs in an isolated iframe through
the MCP Apps bridge and can request fullscreen presentation.

Sources:

- [Plugin architecture](https://developers.openai.com/plugins/concepts/plugins)
- [Using plugins in Codex and ChatGPT](https://learn.chatgpt.com/docs/plugins)
- [MCP Apps optional UI](https://developers.openai.com/plugins/build/chatgpt-ui)

This makes a workspace plugin with a thin local MCP adapter the supported candidate for an in-app
reader. It does not justify replacing the local core or introducing remote conversation storage.

## POC sequence

1. Package the existing opt-in Skill in a personal marketplace plugin, with no reader behavior
   changes.
2. Verify installation and `$codex-session-view` activation in a new Codex Desktop conversation.
3. Add one read-only MCP render tool that returns a versioned `ui://` resource reusing the existing
   reader assets.
4. Test inline and fullscreen rendering, feature-detecting the MCP Apps bridge rather than a host
   product name.
5. Prove that a component can reach only the loopback service under an exact CSP allowlist, or can
   receive UI-only data without making conversation content model-visible.
6. Threat-model Origin, Host, CORS, iframe, and tool-result boundaries before changing the local
   server's policy.

## Commit gates

Do not merge the adapter unless all of these hold:

- Codex Desktop supports the local marketplace and MCP transport used by the POC.
- Conversation text remains on the device and is not added to model-visible tool results.
- The original Codex thread remains unchanged.
- Summary refresh stays manual and uses the existing App Server path.
- The browser reader remains a complete fallback when optional UI is unavailable.
- No broad CORS rule, wildcard CSP domain, remote MCP deployment, or new telemetry is introduced.

If the iframe cannot securely consume loopback data, keep `codex-session-view open` as the Desktop
experience for 1.x and revisit only when a documented local/private UI transport exists.
