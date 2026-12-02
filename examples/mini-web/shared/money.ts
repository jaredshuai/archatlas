/** 金额：以最小货币单位（分）的整数表示，避免浮点误差。 */
export interface Money {
  readonly cents: number;
  readonly currency: string;
}

export function money(cents: number, currency = "USD"): Money {
  return { cents, currency };
}

export function add(left: Money, right: Money): Money {
  assertSameCurrency(left, right);
  return money(left.cents + right.cents, left.currency);
}

export function formatMoney(amount: Money): string {
  return `${(amount.cents / 100).toFixed(2)} ${amount.currency}`;
}

function assertSameCurrency(left: Money, right: Money): void {
  if (left.currency !== right.currency) {
    throw new Error(`currency mismatch: ${left.currency} vs ${right.currency}`);
  }
}
