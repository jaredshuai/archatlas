/** 购物车：按商品与数量累计行小计，依赖商品目录的定价。 */
import type { Product } from "../catalog/product";
import { Pricing } from "../catalog/pricing";
import { add, type Money, money } from "../shared/money";

export interface CartLine {
  readonly product: Product;
  readonly quantity: number;
}

export class CartService {
  private readonly lines: CartLine[] = [];

  add(product: Product, quantity: number): void {
    this.lines.push({ product, quantity });
  }

  lineCount(): number {
    return this.lines.length;
  }

  total(pricing: Pricing): Money {
    return this.lines
      .map((line) => pricing.lineTotal(line.product, line.quantity))
      .reduce((sum, lineTotal) => add(sum, lineTotal), money(0));
  }
}
