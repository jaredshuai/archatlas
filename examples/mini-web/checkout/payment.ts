/** 支付网关：示例中不接真实渠道，只记录扣款结果。 */
import type { Money } from "../shared/money";
import { createLogger } from "../shared/logger";

export interface PaymentResult {
  readonly chargeId: string;
  readonly amount: Money;
}

export class PaymentGateway {
  private readonly logger = createLogger("payment");
  private sequence = 0;

  charge(orderId: string, amount: Money): PaymentResult {
    this.sequence += 1;
    const chargeId = `ch-${orderId}-${this.sequence}`;
    this.logger.info(`charged ${amount.cents} ${amount.currency} for ${orderId}`);
    return { chargeId, amount };
  }
}
