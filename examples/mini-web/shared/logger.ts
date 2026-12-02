/** 极简日志器：只写到控制台，按命名空间区分来源。 */
export interface Logger {
  debug(message: string): void;
  info(message: string): void;
  warn(message: string): void;
}

export function createLogger(namespace: string): Logger {
  const write = (level: string, message: string) => {
    console.log(`[mini-web] ${level} ${namespace}: ${message}`);
  };
  return {
    debug: (message) => write("debug", message),
    info: (message) => write("info", message),
    warn: (message) => write("warn", message),
  };
}
