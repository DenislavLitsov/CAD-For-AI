// Material builds the Lunr index inside this worker. Some Lunr versions join
// edge characters and child IDs without separators. With numeric CAD terms,
// one edge ("0", 123456) then has the same key as ("0", 123) and ("4", 56).
// Merging those nodes can create words missing from the inverted index and
// makes the whole prefix query return no results, including exact op names.
(() => {
  const prototype = self.lunr?.TokenSet?.prototype;
  if (!prototype) return;
  const key = (edges) => prototype.toString.call({ final: false, edges });
  if (key({ 0: { id: 123456 } }) !== key({ 0: { id: 123 }, 4: { id: 56 } })) return;

  prototype.toString = function () {
    if (this._str) return this._str;
    const labels = Object.keys(this.edges).sort();
    return JSON.stringify([this.final, labels.map((label) => [label, this.edges[label].id])]);
  };
})();
