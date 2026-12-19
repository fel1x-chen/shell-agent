package outbox

import (
	"context"
	"testing"

	amqp "github.com/rabbitmq/amqp091-go"
)

func TestPublisherConfirmation(t *testing.T) {
	confirms := make(chan amqp.Confirmation, 1)
	returns := make(chan amqp.Return, 1)
	p := publisher{confirms: confirms, returns: returns}
	ack := amqp.Confirmation{Ack: true}
	confirms <- ack
	if err := p.confirmed(t.Context()); err != nil {
		t.Fatal(err)
	}

	returns <- amqp.Return{ReplyCode: 312}
	confirms <- ack
	if p.confirmed(t.Context()) == nil {
		t.Fatal("accepted an unroutable message despite its return")
	}
	confirms <- amqp.Confirmation{Ack: false}
	if p.confirmed(t.Context()) == nil {
		t.Fatal("accepted a negative confirmation")
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if p.confirmed(ctx) != context.Canceled {
		t.Fatal("ignored cancellation while waiting for a confirmation")
	}
	close(confirms)
	if p.confirmed(t.Context()) == nil {
		t.Fatal("accepted an interrupted publish")
	}
}
