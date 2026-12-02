/** 定价：把商品标价换成金额，并按数量计算含税行小计。 */
import type { Product } from "./product";
import { add, type Money, money } from "../shared/money";

export class Pricing {
  constructor(private readonly taxRatePercent: number) {}

  unitPrice(product: Product): Money {
    return money(product.priceCents);
  }

  lineTotal(product: Product, quantity: number): Money {
    const unit = this.unitPrice(product);
    const subtotal = money(unit.cents * quantity, unit.currency);
    const tax = money(Math.round((subtotal.cents * this.taxRatePercent) / 100), unit.currency);
    return add(subtotal, tax);
  }
}
