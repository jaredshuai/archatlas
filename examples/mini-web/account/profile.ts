/** 客户资料：按客户 ID 读取资料。 */
import { err, ok, type Result } from "../shared/result";

export interface CustomerProfile {
  readonly customerId: string;
  readonly displayName: string;
}

export interface ProfileRepository {
  find(customerId: string): Result<CustomerProfile, "not-found">;
}

export function createProfileRepository(profiles: readonly CustomerProfile[]): ProfileRepository {
  const byId = new Map(profiles.map((profile) => [profile.customerId, profile]));
  return {
    find: (customerId) => {
      const profile = byId.get(customerId);
      return profile ? ok(profile) : err("not-found" as const);
    },
  };
}
