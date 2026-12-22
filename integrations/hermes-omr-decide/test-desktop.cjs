// Exercise the real plugin registration and render with the documented SDK shape.
const fs = require('fs')
const vm = require('vm')
const assert = require('assert')
const source = fs.readFileSync('integrations/hermes-omr-decide/desktop/plugin.js', 'utf8')
  .replace(/^import .*$/gm, '').replace('export default {', 'globalThis.plugin = {')
let focused = 's1', handler, contribution
const listeners = new Set()
const context = {
  CHAT_OVERLAY_AREA: 'chat.overlay',
  useChatOverlay: () => ({ sessionId: focused, composer: { top: 100, left: 0, width: 400 } }),
  useSyncExternalStore: (subscribe, snapshot) => snapshot(),
  jsx: (type, props) => ({ type, props }),
}
vm.runInNewContext(source, context)
context.plugin.register({
  onEvent: (name, fn) => { assert.equal(name, 'plugin.omr-decide.selection'); handler = fn },
  register: item => { contribution = item },
})
assert.equal(contribution.area, 'chat.overlay')
const draw = () => contribution.render()?.props.children || ''
assert.equal(draw(), '')
handler({session_id: 's1', payload: {model: 'model-a', effort: 'low'}})
assert.equal(draw(), 'OMR selected: model-a · effort: low')
handler({session_id: 's2', payload: {model: 'model-b', effort: null}})
assert.equal(draw(), 'OMR selected: model-a · effort: low')
focused = 's2'
assert.equal(draw(), 'OMR selected: model-b · effort: unspecified')
handler({session_id: 's2', payload: {model: null, effort: null}})
assert.equal(draw(), '')
console.log('desktop plugin registration and session display: PASS')
