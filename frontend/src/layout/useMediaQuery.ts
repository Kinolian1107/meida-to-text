import { useCallback, useSyncExternalStore } from "react";

/**
 * Phones and tablets: no pointer that can rest over an element. Some Samsung
 * phones wrongly claim hover support, hence the second half.
 * Keep in step with the touch block in styles/responsive.css.
 */
export const TOUCH_QUERY = "(hover: none), (pointer: coarse)";

export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", onChange);
      return () => media.removeEventListener("change", onChange);
    },
    [query],
  );
  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches);
}
