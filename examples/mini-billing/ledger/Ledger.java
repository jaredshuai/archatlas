package ledger;

import java.util.HashMap;
import java.util.Map;

/** 总账：按账户累计借贷发生额。 */
public final class Ledger {

    private final Map<String, Map<String, Object>> accounts = new HashMap<>();

    public void post(String accountId, String entryType, Object amount) {
        accounts.computeIfAbsent(accountId, key -> new HashMap<>()).merge(entryType, amount, (a, b) -> a);
    }
}
