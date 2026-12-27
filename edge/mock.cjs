/* eslint-disable @typescript-eslint/no-require-imports */
// CI preload only. No actual sockets for outbound requests.
const { EventEmitter } = require("node:events");
const { Readable } = require("node:stream");
require("node:dns/promises").lookup = async host => {
  if (host !== "fixture.invalid") throw Error("unexpected lookup");
  return [{address:"93.184.216.34",family:4}];
};
for (const scheme of ["http","https"]) {
  require("node:"+scheme).request = (opts, onResponse) => {
    if (opts.hostname !== "fixture.invalid" || scheme !== "http") throw Error("unexpected target");
    const req = new EventEmitter();
    req.setTimeout = () => req;
    req.end = () => setImmediate(() => {
      const html = "<html lang='en'><title>Fixture</title><h1>Test</h1></html>";
      const res = Readable.from([Buffer.from(opts.path === "/" ? html : "")]);
      res.statusCode = opts.path === "/" ? 200 : 404;
      res.headers = {"content-type":"text/html"};
      onResponse(res);
    });
    return req;
  };
}
require("node:module").syncBuiltinESMExports();

