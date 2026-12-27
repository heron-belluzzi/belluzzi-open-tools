/* eslint-disable @typescript-eslint/no-require-imports */
// CI preload only. No actual sockets for outbound requests.
const { EventEmitter } = require("node:events");
const { Readable } = require("node:stream");
require("node:dns/promises").lookup = async host => {
  if (host === "mixed.invalid") return [
    { address: "93.184.216.34", family: 4 },
    { address: "127.0.0.1", family: 4 },
  ];
  if (host !== "fixture.invalid") throw Error("unexpected lookup");
  return [{address:"93.184.216.34",family:4}];
};
for (const scheme of ["http","https"]) {
  require("node:"+scheme).request = (opts, onResponse) => {
    if (opts.hostname !== "fixture.invalid") throw Error("unexpected target");
    // Fail the fixture if the transport drops its pinned resolver or changes SNI.
    let pinned = false;
    opts.lookup(opts.hostname, { all:true }, (err,addresses) => {
      pinned = !err && addresses.length === 1 && addresses[0].address === "93.184.216.34";
    });
    if (!pinned || opts.agent !== false || (scheme === "https" && opts.servername !== opts.hostname)) {
      throw Error("missing pin or SNI");
    }
    const req = new EventEmitter();
    req.setTimeout = () => req;
    req.end = () => setTimeout(() => {
      if (opts.path === "/hang") return;
      const html = "<html lang='en'><title>Fixture</title><h1>Test</h1></html>";
      const res = Readable.from([Buffer.from(opts.path === "/" ? html : "")]);
      res.statusCode = opts.path === "/" ? 200 : 404;
      res.headers = {"content-type":"text/html"};
      if (scheme === "https") res.socket = {
        authorized: true,
        getProtocol: () => "TLSv1.3",
        getPeerCertificate: () => ({ issuer: { CN: "Synthetic" } }),
      };
      if (opts.path === "/redirect") {
        res.statusCode = 302;
        res.headers.location = "http://127.0.0.1/";
      }
      if (opts.path === "/oversize") res.headers["content-length"] = "1048577";
      onResponse(res);
    }, opts.path === "/slow" ? 800 : 0);
    return req;
  };
}
require("node:module").syncBuiltinESMExports();
