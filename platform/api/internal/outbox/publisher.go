package outbox

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"
)

type publisher struct {
	channel  *amqp.Channel
	confirms <-chan amqp.Confirmation
	returns  <-chan amqp.Return
}

func relay(ctx context.Context, db *sql.DB, url string) error {
	const timeout = 5 * time.Second
	conn, err := amqp.DialConfig(url, amqp.Config{Dial: amqp.DefaultDial(timeout)})
	if err != nil {
		return errors.New("broker connection failed")
	}
	defer func() { conn.CloseDeadline(time.Now().Add(time.Second)) }()
	// Channel setup and in-flight AMQP writes do not honor context cancellation.
	timer := time.AfterFunc(timeout, func() { conn.CloseDeadline(time.Now()) })
	defer timer.Stop()
	ch, err := conn.Channel()
	if err != nil {
		return err
	}
	if err := ch.Confirm(false); err != nil {
		return err
	}
	p := publisher{
		channel:  ch,
		confirms: ch.NotifyPublish(make(chan amqp.Confirmation, 1)),
		returns:  ch.NotifyReturn(make(chan amqp.Return, 1)),
	}
	for ctx.Err() == nil {
		timer.Reset(timeout)
		err := p.next(ctx, db)
		timer.Stop()
		switch err {
		case nil:
			continue
		case sql.ErrNoRows:
			select {
			case <-ctx.Done():
			case <-time.After(250 * time.Millisecond):
			}
		default:
			return err
		}
	}
	return ctx.Err()
}

func (p *publisher) publish(ctx context.Context, runner string, job notification) error {
	queue := "shell-team." + runner
	if _, err := p.channel.QueueDeclare(queue, true, false, false, false, nil); err != nil {
		return err
	}
	body, err := json.Marshal(job)
	if err != nil {
		return err
	}
	if err := p.channel.PublishWithContext(ctx, "", queue, true, false, amqp.Publishing{
		ContentType: "application/json", DeliveryMode: amqp.Persistent, Body: body,
	}); err != nil {
		return err
	}
	return p.confirmed(ctx)
}

func (p *publisher) confirmed(ctx context.Context) error {
	select {
	case <-ctx.Done():
		return ctx.Err()
	case confirm, ok := <-p.confirms:
		if !ok || !confirm.Ack {
			return errors.New("broker did not confirm delivery")
		}
	}
	// An unroutable mandatory message is returned before the broker ACKs it.
	select {
	case <-p.returns:
		return errors.New("broker returned notification")
	default:
		return nil
	}
}
