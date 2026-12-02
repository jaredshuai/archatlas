/** 地址簿：维护收货地址，并给出客户的默认地址。 */
import { createLogger } from "../shared/logger";

export interface Address {
  readonly line: string;
  readonly city: string;
  readonly country: string;
}

const addresses = new Map<string, Address>();

export function saveAddress(customerId: string, address: Address): void {
  createLogger("addresses").info(`saved address for ${customerId}`);
  addresses.set(customerId, address);
}

export async function defaultAddress(customerId: string): Promise<Address> {
  return addresses.get(customerId) ?? { line: "1 Main Street", city: "Springfield", country: "US" };
}
