/** 商品目录：商品模型与只读仓储。 */
import { err, ok, type Result } from "../shared/result";

export interface Product {
  readonly sku: string;
  readonly title: string;
  readonly priceCents: number;
}

export interface ProductRepository {
  findBySku(sku: string): Result<Product, "not-found">;
}

export function createProductRepository(products: readonly Product[]): ProductRepository {
  const bySku = new Map(products.map((product) => [product.sku, product]));
  return {
    findBySku: (sku) => {
      const product = bySku.get(sku);
      return product ? ok(product) : err("not-found" as const);
    },
  };
}
