package main

import (
	"context"
	"crypto/tls"
	"net/http"
	"net/http/httputil"
	"net/url"
	"sync"
	"time"
)

// certMaxAge is how long a certificate is served from memory before it's read again. Reading it
// is also what makes Tailscale check whether it's due for renewal, so it can't be kept for good.
const certMaxAge = time.Hour

// certCache keeps the node's certificate in memory. Tailscale's own lookup reads and parses it
// from disk for every connection, and the first lookup after a start also asks Let's Encrypt
// whether to renew it, which the first visitor would wait for.
type certCache struct {
	fetch func(*tls.ClientHelloInfo) (*tls.Certificate, error)

	mu   sync.Mutex
	name string
	cert *tls.Certificate
	at   time.Time
}

func (c *certCache) get(hello *tls.ClientHelloInfo) (*tls.Certificate, error) {
	c.mu.Lock()
	cert, fresh := c.cert, c.name == hello.ServerName && time.Since(c.at) < certMaxAge
	c.mu.Unlock()
	if cert != nil && fresh {
		return cert, nil
	}
	cert, err := c.fetch(hello)
	if err != nil {
		return nil, err
	}
	c.mu.Lock()
	c.name, c.cert, c.at = hello.ServerName, cert, time.Now()
	c.mu.Unlock()
	return cert, nil
}

// warm gets domain's certificate before anyone asks for it. A new address has none until it's
// first needed, and Let's Encrypt takes over half a minute to issue one. A failure is left for
// the next connection, which asks again.
func (c *certCache) warm(domain string, issue func(ctx context.Context, domain string) error) {
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	if err := issue(ctx, domain); err != nil {
		return
	}
	_, _ = c.get(&tls.ClientHelloInfo{ServerName: domain})
}

// tlsConfig offers HTTP/2, which tsnet's own config doesn't. A connection through Funnel takes
// about half a second to open, and an HTTP/1.1 browser opens up to six to load the console.
func (c *certCache) tlsConfig() *tls.Config {
	return &tls.Config{GetCertificate: c.get, NextProtos: []string{"h2", "http/1.1"}}
}

func newProxy(backend *url.URL) http.Handler {
	proxy := httputil.NewSingleHostReverseProxy(backend)
	// Forward the original public host + scheme so the backend's OAuth flow sees the
	// `.ts.net` origin (the cookie set on /auth/login then matches /auth/callback).
	defaultDirector := proxy.Director
	proxy.Director = func(r *http.Request) {
		origHost := r.Host
		defaultDirector(r) // rewrites r.URL + sets r.Host = backend host
		r.Header.Set("X-Forwarded-Host", origHost)
		r.Header.Set("X-Forwarded-Proto", "https") // Funnel terminates TLS for us
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	// One HTTP/2 visitor sends its requests side by side; the default keeps two connections.
	transport.MaxIdleConnsPerHost = 32
	// Under uvicorn's 5 seconds, so a request never goes out on a connection it's closing.
	transport.IdleConnTimeout = 4 * time.Second
	proxy.Transport = transport
	return proxy
}

func newServer(handler http.Handler) *http.Server {
	return &http.Server{
		Handler:     handler,
		IdleTimeout: 5 * time.Minute,
		// A visitor whose laptop slept or changed networks is gone without closing anything.
		HTTP2: &http.HTTP2Config{SendPingTimeout: 30 * time.Second, PingTimeout: 15 * time.Second},
	}
}
