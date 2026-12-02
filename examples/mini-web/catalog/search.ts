/** 商品搜索：组合仓储与定价，返回带价格的搜索结果。 */
import type { Product, ProductRepository } from "./product";
import { Pricing } from "./pricing";
import {
  err,
  ok,
  type Result,
} from "../shared/result";

export interface SearchHit {
  readonly product: Product;
  readonly unitPriceCents: number;
}

export interface ProductSearchService {
  lookup(sku: string): Result<SearchHit, "not-found">;
}

export function createProductSearchService(products: ProductRepository, pricing: Pricing): ProductSearchService {
  return {
    lookup: (sku) => {
      const found = products.findBySku(sku);
      if (!found.ok) {
        return err(found.error);
      }
      return ok({ product: found.value, unitPriceCents: pricing.unitPrice(found.value).cents });
    },
  };
}
