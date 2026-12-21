const { test } = require('node:test');
const assert = require('node:assert/strict');
const { average } = require('./average');
test('average', () => { assert.equal(average([]),0); assert.equal(average(['2','4']),3); assert.equal(average([1,2,6]),3); assert.equal(average(['-1',3]),1); });
