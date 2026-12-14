/**
 * One action at a time. `run` starts the action only when none is running and resolves to its
 * result; while one is running it does nothing and resolves to `undefined`, so a double click or
 * a second tap can never send the same change twice, and two changes to the same exercise's sets
 * can never overwrite each other. The lock is always released, even when the action throws.
 */
export function createLock() {
  let busy = false;
  return {
    get busy() {
      return busy;
    },
    async run<T>(action: () => Promise<T>): Promise<T | undefined> {
      if (busy) return undefined;
      busy = true;
      try {
        return await action();
      } finally {
        busy = false;
      }
    },
  };
}
