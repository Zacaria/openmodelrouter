const assert=require('assert'); const {queryString}=require('./query');
assert.strictEqual(queryString({}), '');
assert.strictEqual(queryString({q:'a b&c',tag:['one','two'],skip:null,n:0}), 'q=a+b%26c&tag=one&tag=two&n=0');
assert.strictEqual(queryString({x:[],y:false,z:undefined}), 'y=false');
