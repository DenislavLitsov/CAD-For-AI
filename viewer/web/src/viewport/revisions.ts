// Keep only large, named revisions of the current model in this tab. The byte
// budget is the sum of their source GLB lengths, excluding renderer allocations.
type Stored<T> = { value: T; bytes: number };
export class RevisionCache<T> {
  private scope = "";
  private entries = new Map<string, Stored<T>>();
  private bytes = 0;
  private readonly budget: number;
  private readonly minimum: number;

  constructor(budget = 96 * 1024 ** 2, minimum = 2 * 1024 ** 2) {
    this.budget = budget;
    this.minimum = minimum;
  }

  select(scope: string) {
    if (scope === this.scope) return;
    this.scope = scope;
    this.entries.clear();
    this.bytes = 0;
  }

  get = (hash: string, quality: string): T | undefined => {
    const key = JSON.stringify([hash, quality]);
    const entry = this.entries.get(key);
    if (!entry) return;
    this.entries.delete(key);
    this.entries.set(key, entry);
    return entry.value;
  };

  remember(hash: string, quality: string, bytes: number, value: T) {
    if (!this.scope || !Number.isSafeInteger(bytes) || bytes < this.minimum || bytes > this.budget) return false;
    const key = JSON.stringify([hash, quality]);
    const evict = (id: string) => {
      const entry = this.entries.get(id);
      if (entry) this.bytes -= entry.bytes;
      this.entries.delete(id);
    };
    evict(key);
    while (this.entries.size >= 2 || this.bytes + bytes > this.budget) evict(this.entries.keys().next().value!);
    this.entries.set(key, { value, bytes });
    this.bytes += bytes;
    return true;
  }
}
