/**
 * Where focus goes around the results panel, free of React. One instance lives as long as the
 * workspace, so its methods keep their identity and effects that depend on them run once.
 */
type Focusable = { isConnected: boolean; focus(options?: FocusOptions): void };

export class PanelFocus<E extends Focusable = HTMLElement> {
  private opener: E | null = null;
  private openerKey: string | null = null;
  private requested = false;

  /** `composer` finds the chat's input, the fallback when no button opened the search shown. */
  constructor(private readonly composer: () => E | null) {}

  /** A reference button opened the search with this key: remember it and ask for focus. */
  opened = (opener: E | null, key: string): void => {
    this.opener = opener;
    this.openerKey = key;
    this.requested = true;
  };

  /** Whether an explicit open asked to move focus into the panel; asking clears it. */
  takeRequest = (): boolean => {
    const asked = this.requested;
    this.requested = false;
    return asked;
  };

  /**
   * Where focus goes when the panel closes: the button that opened the search shown, while it is
   * on the page; otherwise (the panel opened by itself, or an older button opened another
   * search) the composer.
   */
  returnTarget = (shownKey: string | null): E | null => {
    if (this.opener?.isConnected && shownKey !== null && shownKey === this.openerKey) {
      return this.opener;
    }
    return this.composer();
  };
}
