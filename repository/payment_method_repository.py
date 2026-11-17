"""Database functions for payout payment methods."""
from extensions import db
from model.model import PaymentMethod


def create_payment_method(user_id, fields, is_default):
    method = PaymentMethod(user_id=user_id, is_default=is_default, **fields)
    db.session.add(method)
    db.session.flush()
    return method


def get_payment_method(method_id):
    return db.session.get(PaymentMethod, method_id)


def list_payment_methods(user_id):
    return (
        PaymentMethod.query.filter_by(user_id=user_id)
        .order_by(PaymentMethod.is_default.desc(), PaymentMethod.id)
        .all()
    )


def count_payment_methods(user_id):
    return PaymentMethod.query.filter_by(user_id=user_id).count()


def clear_default(user_id):
    PaymentMethod.query.filter_by(user_id=user_id, is_default=True).update(
        {"is_default": False}, synchronize_session=False
    )
    db.session.flush()


def update_payment_method(method, fields, is_default=None):
    for name, value in fields.items():
        setattr(method, name, value)
    if is_default is not None:
        method.is_default = is_default
    db.session.flush()
    return method
