/** @typedef {{id:number,text:string}} Tile */
/** @param {Tile[]} tiles @param {number[]} selected */
export function validSelection(tiles,selected){
  if(!Array.isArray(selected)||selected.length>tiles.length)return [];
  const allowed=new Set(tiles.map(t=>t.id));
  return selected.every(id=>Number.isInteger(id)&&allowed.has(id))&&new Set(selected).size===selected.length?[...selected]:[]
}
/** @param {Tile[]} tiles @param {number[]} selected @param {number} id */
export function toggleTile(tiles,selected,id){
  const current=validSelection(tiles,selected);
  if(!tiles.some(t=>t.id===id))return current;
  return current.includes(id)?current.filter(x=>x!==id):[...current,id]
}
/** @param {Tile[]} tiles @param {number[]} selected */
export function assemblySubmission(tiles,selected){
  const current=validSelection(tiles,selected);
  return tiles.length>0&&current.length===tiles.length?JSON.stringify(current):null
}
