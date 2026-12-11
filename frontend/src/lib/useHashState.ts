import { useCallback, useEffect, useState } from "react";

/** Keep a small piece of state in the URL hash (e.g. #city=835&module=heat)
 *  so views can be bookmarked and shared, and Back/Forward work. */
export function useHashParam(key: string): [string | null, (value: string | null) => void] {
  const read = useCallback(() => new URLSearchParams(window.location.hash.slice(1)).get(key), [key]);
  const [value, setValue] = useState<string | null>(read);

  useEffect(() => {
    const onChange = () => setValue(read());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, [read]);

  const update = useCallback(
    (next: string | null) => {
      const params = new URLSearchParams(window.location.hash.slice(1));
      if (next === null) params.delete(key);
      else params.set(key, next);
      const hash = params.toString();
      window.history.pushState(null, "", hash ? `#${hash}` : window.location.pathname + window.location.search);
      setValue(next);
      // pushState fires no event: tell other components that read the URL.
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    },
    [key],
  );
  return [value, update];
}
