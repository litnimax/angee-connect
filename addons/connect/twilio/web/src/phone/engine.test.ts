import { beforeEach, expect, test, vi } from "vitest";

const sdk = vi.hoisted(() => ({
  register: vi.fn(), connect: vi.fn(), destroy: vi.fn(),
  handlers: new Map<string, () => void>(),
}));

vi.mock("@twilio/voice-sdk", () => ({
  Device: class {
    on(event: string, handler: () => void) { sdk.handlers.set(event, handler); }
    register = sdk.register;
    connect = sdk.connect;
    destroy = sdk.destroy;
  },
}));

beforeEach(() => {
  vi.resetModules();
  vi.resetAllMocks();
  sdk.handlers.clear();
  sdk.register.mockImplementation(async () => sdk.handlers.get("registered")?.());
});

const token = async () => ({ token: "test", identity: "agent", edge: "", recordCalls: false });

test("failed registration releases the SDK device before another attempt", async () => {
  const { phoneEngine } = await import("./engine");
  sdk.register.mockRejectedValueOnce(new Error("Registration refused"));
  await phoneEngine.ensureStarted(token);
  expect(sdk.destroy).toHaveBeenCalledOnce();
  expect(phoneEngine.getState().status).toBe("unavailable");
  await phoneEngine.ensureStarted(token);
  expect(phoneEngine.getState().status).toBe("ready");
});

test("a rejected connect shows the failure and allows another attempt", async () => {
  const { phoneEngine } = await import("./engine");
  await phoneEngine.ensureStarted(token);
  sdk.connect.mockRejectedValue(new Error("Microphone unavailable"));
  await phoneEngine.connect("+12025550123");
  expect(phoneEngine.getState()).toMatchObject({ status: "error", peer: "", message: "Microphone unavailable" });
  await phoneEngine.connect("+12025550124");
  expect(sdk.connect).toHaveBeenCalledTimes(2);
});

test("a pending connect cannot place a second call", async () => {
  const { phoneEngine } = await import("./engine");
  await phoneEngine.ensureStarted(token);
  let reject!: (error: Error) => void;
  sdk.connect.mockReturnValue(new Promise((_resolve, rejectCall) => { reject = rejectCall; }));
  const pending = phoneEngine.connect("+12025550123");
  await phoneEngine.connect("+12025550124");
  expect(sdk.connect).toHaveBeenCalledOnce();
  reject(new Error("Canceled test"));
  await pending;
});

test("the accepted leg identity remains available for notes after disconnect", async () => {
  const { phoneEngine } = await import("./engine");
  await phoneEngine.ensureStarted(token);
  const handlers = new Map<string, () => void>();
  const call = { parameters: { CallSid: "" }, isMuted: () => false,
    on: (event: string, handler: () => void) => { handlers.set(event, handler); } };
  sdk.connect.mockResolvedValue(call);
  await phoneEngine.connect("+12025550123");
  call.parameters.CallSid = "CA-test";
  handlers.get("accept")?.();
  expect(phoneEngine.getState()).toMatchObject({ callSid: "CA-test", status: "active" });
  handlers.get("disconnect")?.();
  expect(phoneEngine.getState()).toMatchObject({ callSid: "CA-test", status: "ready" });
});
