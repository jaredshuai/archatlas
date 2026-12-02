package shared;

import java.time.Clock;
import java.time.Instant;

/** 时间源：所有模块通过它取当前时间，便于测试替换。 */
public final class ClockHolder {

    private static Clock clock = Clock.systemUTC();

    public static synchronized Instant now() {
        return clock.instant();
    }

    static synchronized void override(Clock replacement) {
        clock = replacement;
    }
}
