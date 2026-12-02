/** 会话：记住当前登录的客户，登录状态落在进程内存储里。 */
import type { CustomerProfile } from "./profile";
import storage = require("../shared/storage");

const state = storage.createMemoryStorage();

export function currentCustomerId(): string | undefined {
  return state.get("customerId");
}

export function signIn(profile: CustomerProfile): void {
  state.set("customerId", profile.customerId);
}

export function signOut(): void {
  state.delete("customerId");
}
