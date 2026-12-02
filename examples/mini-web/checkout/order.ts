/** 下单：结算购物车、扣款，并发往默认收货地址。地址簿按需动态加载。 */
import type { Address } from "../account/addresses";
import type { Pricing } from "../catalog/pricing";
import { createLogger } from "../shared/logger";
import { CartService } from "./cart";
import { PaymentGateway } from "./payment";

export interface PlacedOrder {
  readonly orderId: string;
  readonly chargeId: string;
  readonly shippingTo: Address;
}

export class PlaceOrderService {
  private readonly logger = createLogger("order");
  private sequence = 0;

  constructor(
    private readonly cart: CartService,
    private readonly payments: PaymentGateway,
  ) {}

  async place(pricing: Pricing): Promise<PlacedOrder> {
    this.sequence += 1;
    const orderId = `ord-${this.sequence}`;
    const amount = this.cart.total(pricing);
    const { chargeId } = this.payments.charge(orderId, amount);
    const { defaultAddress } = await import("../account/addresses");
    const shippingTo = await defaultAddress("customer-1");
    this.logger.info(`placed ${orderId}`);
    return { orderId, chargeId, shippingTo };
  }
}
