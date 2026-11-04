import { defineE2EConfig } from "@angee/e2e";

export default defineE2EConfig({
  overrides: {
    workers: 1,
    outputDir: "../../.context/e2e/test-results",
    retries: 0,
    use: {
      trace: "off",
      launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
    },
  },
});
