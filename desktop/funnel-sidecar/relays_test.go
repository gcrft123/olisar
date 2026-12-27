package main

import (
	"context"
	"errors"
	"net/netip"
	"sync"
	"testing"
	"testing/synctest"

	"tailscale.com/ipn/ipnstate"
	"tailscale.com/types/key"
)

func peers(at ...string) *ipnstate.Status {
	st := &ipnstate.Status{Peer: map[key.NodePublic]*ipnstate.PeerStatus{}}
	add := func(p *ipnstate.PeerStatus) { st.Peer[key.NewNode().Public()] = p }
	for _, a := range at {
		add(&ipnstate.PeerStatus{HostName: relayName, TailscaleIPs: []netip.Addr{netip.MustParseAddr(a)}})
	}
	add(&ipnstate.PeerStatus{HostName: "laptop", TailscaleIPs: []netip.Addr{netip.MustParseAddr("100.64.0.9")}})
	add(&ipnstate.PeerStatus{HostName: relayName}) // no address yet
	return st
}

// Relays arrive over a few updates, and one that has only just appeared can refuse the ping.
// Each is pinged until it answers, then left alone, and the operator's own devices never are.
func TestEveryRelayIsGreetedOnce(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var mu sync.Mutex
		asked, tries, answered := 0, map[string]int{}, map[string]int{}
		status := func(context.Context) (*ipnstate.Status, error) {
			asked++
			switch asked {
			case 1:
				return nil, errors.New("not up yet")
			case 2:
				return peers("fd7a::1"), nil
			}
			return peers("fd7a::1", "fd7a::2"), nil
		}
		ping := func(_ context.Context, ip netip.Addr) error {
			mu.Lock()
			defer mu.Unlock()
			tries[ip.String()]++
			if ip.String() == "fd7a::1" && tries["fd7a::1"] < 3 {
				return errors.New("no matching peer")
			}
			answered[ip.String()]++
			return nil
		}
		greetRelays(status, ping)
		if len(answered) != 2 || answered["fd7a::1"] != 1 || answered["fd7a::2"] != 1 {
			t.Fatalf("relays that answered: %v", answered)
		}
		if tries["fd7a::1"] != 3 {
			t.Fatalf("the relay that refused twice was pinged %d times", tries["fd7a::1"])
		}
	})
}

func TestARelayThatNeverAnswersIsGivenUpOn(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		greetRelays(
			func(context.Context) (*ipnstate.Status, error) { return peers("fd7a::1"), nil },
			func(context.Context, netip.Addr) error { return errors.New("no answer") },
		) // returns at all
	})
}
