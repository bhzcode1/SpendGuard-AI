import { useEffect } from "react";
import { useAuth, useClerk, UserButton } from "@clerk/react";
import { setExternalTokenGetter } from "../api";

export interface ClerkSessionState {
  enabled: boolean;
  loaded: boolean;
  signedIn: boolean;
  openSignIn: () => void;
  openSignUp: () => void;
  signOut: () => Promise<void>;
}

/**
 * Mounted ONLY when `<ClerkProvider>` wraps the tree (i.e. `VITE_CLERK_PUBLISHABLE_KEY` is set).
 * Keeps Clerk hooks out of the core App tree so local/fallback auth mode never violates Rules of Hooks.
 */
export function ClerkBridge({ onState }: { onState: (state: ClerkSessionState) => void }) {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const clerk = useClerk();

  useEffect(() => {
    if (isSignedIn) {
      setExternalTokenGetter(() => getToken());
    } else {
      setExternalTokenGetter(null);
    }
    return () => setExternalTokenGetter(null);
  }, [isSignedIn, getToken]);

  useEffect(() => {
    onState({
      enabled: true,
      loaded: isLoaded,
      signedIn: Boolean(isSignedIn),
      openSignIn: () => clerk.openSignIn(),
      openSignUp: () => clerk.openSignUp(),
      signOut: async () => {
        setExternalTokenGetter(null);
        await clerk.signOut();
      },
    });
  }, [isLoaded, isSignedIn, clerk, onState]);

  return null;
}

export function ClerkUserMenu() {
  return (
    <UserButton
      appearance={{
        elements: {
          avatarBox: { width: "30px", height: "30px" },
        },
      }}
    />
  );
}
