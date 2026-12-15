import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ConfigProvider, theme } from "antd";
import "antd/dist/reset.css";
import React from "react";
import { createRoot } from "react-dom/client";

import { App } from "./app/App";
import { ActivityProvider } from "./features/activity/ActivityProvider";
import "./styles.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
});

const prefersDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? true;

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <ConfigProvider
        theme={{
          algorithm: prefersDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
          token: { borderRadius: 8 },
        }}
      >
        <ActivityProvider>
          <App />
        </ActivityProvider>
      </ConfigProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);