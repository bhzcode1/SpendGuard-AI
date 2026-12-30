import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ClerkProvider } from "@clerk/react";
import "./styles.css";
import App from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";

const clerkPublishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY?.trim();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      {clerkPublishableKey ? (
        <ClerkProvider
          publishableKey={clerkPublishableKey}
          afterSignOutUrl="/"
          appearance={{
            variables: {
              colorPrimary: "#7b3237",
              colorPrimaryForeground: "#efe6d8",
              colorBackground: "#f2ede2",
              colorForeground: "#1b1613",
              colorInput: "#f7f3ea",
              colorInputForeground: "#1b1613",
              colorBorder: "#cfcabb",
              borderRadius: "10px",
              fontFamily: '"Inter Tight", "Plus Jakarta Sans", system-ui, sans-serif',
              fontFamilyMono: '"JetBrains Mono", ui-monospace, monospace',
            },
          }}
        >
          <App clerkEnabled={true} />
        </ClerkProvider>
      ) : (
        <App clerkEnabled={false} />
      )}
    </ErrorBoundary>
  </StrictMode>
);
