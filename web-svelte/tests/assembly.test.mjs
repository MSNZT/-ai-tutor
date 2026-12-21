import test from 'node:test';
import assert from 'node:assert/strict';
import {validSelection,toggleTile,assemblySubmission} from '../src/features/session/assembly.js';

const tiles=[{id:0,text:'name?'},{id:1,text:'your'},{id:2,text:'What'},{id:3,text:'is'}];
test('assembly keeps actual chosen order and supports correction',()=>{
  let selected=[];
  for(const id of [2,1,3,0])selected=toggleTile(tiles,selected,id);
  assert.equal(assemblySubmission(tiles,selected),'[2,1,3,0]');
  selected=toggleTile(tiles,selected,1);
  selected=toggleTile(tiles,selected,3);
  selected=toggleTile(tiles,selected,0);
  for(const id of [3,1,0])selected=toggleTile(tiles,selected,id);
  assert.equal(assemblySubmission(tiles,selected),'[2,3,1,0]');
});
test('partial, duplicate and foreign tile IDs cannot be submitted',()=>{
  for(const bad of [[2,3,1],[2,3,1,1],[2,3,1,4],[2,3,1,false]]){
    assert.equal(assemblySubmission(tiles,bad),null);
  }
  assert.deepEqual(validSelection(tiles,[99,0]),[]);
  assert.deepEqual(toggleTile(tiles,[2],99),[2]);
});
