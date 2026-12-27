package main

import (
	"context"
	"crypto/tls"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// testCert is httptest's self-signed certificate, for example.com.
func testCert(t *testing.T) (*tls.Certificate, *http.Transport) {
	t.Helper()
	s := httptest.NewTLSServer(http.NotFoundHandler())
	t.Cleanup(s.Close)
	return &s.TLS.Certificates[0], s.Client().Transport.(*http.Transport)
}

// serve runs the sidecar's server in front of backend and returns a client that reaches it.
func serve(t *testing.T, backend http.Handler, h2 bool) (*http.Client, *atomic.Int32) {
	t.Helper()
	b := httptest.NewServer(backend)
	t.Cleanup(b.Close)
	target, _ := url.Parse(b.URL)
	cert, trusted := testCert(t)
	certs := &certCache{fetch: func(*tls.ClientHelloInfo) (*tls.Certificate, error) { return cert, nil }}
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	srv := newServer(newProxy(target))
	go srv.Serve(tls.NewListener(ln, certs.tlsConfig()))
	t.Cleanup(func() { srv.Close() })

	var dials atomic.Int32
	tr := &http.Transport{
		TLSClientConfig:   &tls.Config{RootCAs: trusted.TLSClientConfig.RootCAs},
		ForceAttemptHTTP2: h2,
		DialContext: func(ctx context.Context, network, _ string) (net.Conn, error) {
			dials.Add(1)
			return (&net.Dialer{}).DialContext(ctx, network, ln.Addr().String())
		},
	}
	t.Cleanup(tr.CloseIdleConnections)
	return &http.Client{Transport: tr, Timeout: 10 * time.Second}, &dials
}

func TestABrowsersRequestsShareOneHTTP2Connection(t *testing.T) {
	const n = 12
	var together sync.WaitGroup
	together.Add(n)
	client, dials := serve(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/together" { // answered only once all of them are here
			together.Done()
			together.Wait()
		}
		w.Write([]byte("ok"))
	}), true)
	if r, err := client.Get("https://example.com/first"); err != nil || r.ProtoMajor != 2 {
		t.Fatalf("got %v, %v; want an HTTP/2 answer", r, err)
	} else {
		io.Copy(io.Discard, r.Body)
		r.Body.Close()
	}
	errs := make(chan error, n)
	for range n {
		go func() {
			r, err := client.Get("https://example.com/together")
			if err == nil {
				r.Body.Close()
			}
			errs <- err
		}()
	}
	for range n {
		if err := <-errs; err != nil {
			t.Fatal(err)
		}
	}
	if got := dials.Load(); got != 1 {
		t.Errorf("opened %d connections, want 1", got)
	}
}

// The backend trusts these headers to tell a remote visitor from the operator (api/trust.py),
// so they have to be the same over either protocol, whatever the visitor sends.
func TestForwardedHeaders(t *testing.T) {
	for _, h2 := range []bool{true, false} {
		client, _ := serve(t, http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			for _, k := range []string{"X-Forwarded-Host", "X-Forwarded-Proto", "X-Forwarded-For", "Cookie"} {
				w.Header().Set("Got-"+k, r.Header.Get(k))
			}
		}), h2)
		req, _ := http.NewRequest("GET", "https://example.com/", nil)
		req.Header.Set("X-Forwarded-Host", "127.0.0.1")
		req.Header.Set("X-Forwarded-Proto", "http")
		req.Header.Set("Cookie", "a=1; b=2")
		r, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		r.Body.Close()
		want := map[string]string{
			"Got-X-Forwarded-Host": "example.com", "Got-X-Forwarded-Proto": "https",
			"Got-X-Forwarded-For": "127.0.0.1", "Got-Cookie": "a=1; b=2",
		}
		for k, v := range want {
			if got := r.Header.Get(k); got != v {
				t.Errorf("h2=%v: %s = %q, want %q", h2, k, got, v)
			}
		}
	}
}

func TestCertificateIsReadOnceAnHour(t *testing.T) {
	var reads int
	c := &certCache{fetch: func(*tls.ClientHelloInfo) (*tls.Certificate, error) {
		reads++
		return &tls.Certificate{}, nil
	}}
	hello := &tls.ClientHelloInfo{ServerName: "olisar.tail1.ts.net"}
	for range 3 {
		if _, err := c.get(hello); err != nil {
			t.Fatal(err)
		}
	}
	if reads != 1 {
		t.Errorf("read %d times, want 1", reads)
	}
	c.at = c.at.Add(-certMaxAge)
	c.get(hello)
	if reads != 2 {
		t.Errorf("read %d times after it went stale, want 2", reads)
	}
	c.get(&tls.ClientHelloInfo{ServerName: "everest.tail1.ts.net"}) // another name isn't served this one
	if reads != 3 {
		t.Errorf("read %d times after a different name, want 3", reads)
	}
}

func TestAFailedCertificateIsAskedForAgain(t *testing.T) {
	fail := true
	c := &certCache{fetch: func(*tls.ClientHelloInfo) (*tls.Certificate, error) {
		if fail {
			return nil, errors.New("rate limited")
		}
		return &tls.Certificate{}, nil
	}}
	c.warm("olisar.tail1.ts.net", func(context.Context, string) error { return errors.New("offline") })
	hello := &tls.ClientHelloInfo{ServerName: "olisar.tail1.ts.net"}
	if _, err := c.get(hello); err == nil {
		t.Fatal("want the fetch's error")
	}
	fail = false
	if _, err := c.get(hello); err != nil {
		t.Fatal(err)
	}
}
