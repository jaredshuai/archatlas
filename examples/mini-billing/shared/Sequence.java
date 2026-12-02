package shared;

import java.util.concurrent.atomic.AtomicLong;

/** 进程内单调递增的业务编号；示例中不保证跨进程唯一。 */
public final class Sequence {

    private final AtomicLong counter = new AtomicLong();

    public String next(String prefix) {
        return prefix + "-" + counter.incrementAndGet();
    }
}
