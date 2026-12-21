const assert=require('assert'); const {uniqueWords}=require('./words');
assert.deepStrictEqual(uniqueWords([]),[]);
assert.deepStrictEqual(uniqueWords(['Hi','hi','CAT','cat','HI','dog']),['Hi','CAT','dog']);
assert.deepStrictEqual(uniqueWords(['a','A','b','B','a']),['a','b']);
