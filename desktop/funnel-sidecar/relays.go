package main

import (
	"context"
	"errors"
	"net/netip"
	"sync"
	"time"

	"tailscale.com/client/local"
	"tailscale.com/ipn/ipnstate"
	"tailscale.com/tailcfg"
)

// relayName is what Tailscale calls the machines that pass Funnel visitors on to a node. They're
// peers of the node for as long as it has Funnel on.
const relayName = "funnel-ingress-node"

// relayWindow is how long after a start to watch for relays: control sends them a moment after
// Funnel is switched on, and not all at once.
const relayWindow = 15 * time.Second

// relayRetry is how long to leave a relay that didn't answer. One that has just appeared often
// can't be pinged yet.
const relayRetry = 500 * time.Millisecond

// greetRelays contacts every Funnel relay, so each starts a new WireGuard session with this
// process. A relay that carried a visitor in the last few minutes still has a session with the
// process this one replaced. It keeps sending into that one, and only gives up on it after 15
// seconds without an answer, which the first visitor after a restart would wait out.
func greetRelays(status func(context.Context) (*ipnstate.Status, error), ping func(context.Context, netip.Addr) error) {
	ctx, cancel := context.WithTimeout(context.Background(), relayWindow)
	defer cancel()
	seen := map[netip.Addr]bool{}
	var wg sync.WaitGroup
	defer wg.Wait()
	for {
		if st, err := status(ctx); err == nil {
			for _, ip := range relays(st) {
				if seen[ip] {
					continue
				}
				seen[ip] = true
				wg.Go(func() {
					for ping(ctx, ip) != nil && sleep(ctx, relayRetry) {
					}
				})
			}
		}
		if !sleep(ctx, 250*time.Millisecond) {
			return
		}
	}
}

// relays returns an address of each Funnel relay among the node's peers.
func relays(st *ipnstate.Status) []netip.Addr {
	var found []netip.Addr
	for _, p := range st.Peer {
		if p.HostName == relayName && len(p.TailscaleIPs) > 0 {
			found = append(found, p.TailscaleIPs[0])
		}
	}
	return found
}

// pinger sends a ping that needs a WireGuard session with the machine it goes to.
func pinger(lc *local.Client) func(context.Context, netip.Addr) error {
	return func(ctx context.Context, ip netip.Addr) error {
		ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
		defer cancel()
		res, err := lc.Ping(ctx, ip, tailcfg.PingTSMP)
		if err == nil && res.Err != "" {
			err = errors.New(res.Err)
		}
		return err
	}
}

// sleep waits for d, and reports false if ctx ended first.
func sleep(ctx context.Context, d time.Duration) bool {
	select {
	case <-ctx.Done():
		return false
	case <-time.After(d):
		return true
	}
}
