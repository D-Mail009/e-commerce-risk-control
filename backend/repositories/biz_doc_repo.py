from core.database import execute, execute_insert, query_one


_FIND_ORDER = """SELECT id, order_no, buyer_id, product_name, category, amount, status, pre_risk_status, pay_status,
    shipping_address, shipping_phone, ordered_at, created_at, updated_at FROM orders WHERE order_no
    = %s"""


def find_order(conn, order_no):
    return query_one(conn, _FIND_ORDER, (order_no,))


def find_order_for_update(conn, order_no):
    return query_one(conn, _FIND_ORDER + " FOR UPDATE", (order_no,))


def create_order(conn, order_no, buyer_id, device_id, ip, product_name, category, amount,
        shipping_address, shipping_phone, ordered_at):
    return execute_insert(conn, """
        INSERT INTO orders (order_no, buyer_id, device_id, ip, product_name, category, amount, status,
        pay_status, shipping_address, shipping_phone, ordered_at, created_at) VALUES (%s, %s, %s, %s, %s, %s,
        %s, 'created', 'unpaid', %s, %s, %s, %s)""",
        (order_no, buyer_id, device_id, ip, product_name, category, amount, shipping_address,
         shipping_phone, ordered_at, ordered_at))


def mark_order_paid(conn, order_id):
    return execute(conn, """
        UPDATE orders SET status = 'paid_shipping', pay_status = 'paid', updated_at = UTC_TIMESTAMP(3) WHERE
        id = %s AND status = 'created'""",
        (order_id,))


def switch_order_status(conn, order_id, new_status, set_pre_risk=False):
    if set_pre_risk:
        return execute(conn, """UPDATE orders SET pre_risk_status=COALESCE(pre_risk_status,'created'),
            status=%s,updated_at=UTC_TIMESTAMP(3) WHERE id=%s AND status='created'""", (new_status, order_id))
    return execute(conn, """UPDATE orders SET status=%s,pre_risk_status=NULL,
        updated_at=UTC_TIMESTAMP(3) WHERE id=%s""", (new_status, order_id))


_FIND_COUPON = """SELECT id, coupon_record_no, buyer_id, coupon_code, coupon_name, face_value, status, expire_at,
    claimed_at, updated_at FROM coupon_records WHERE coupon_record_no = %s"""


def find_coupon(conn, coupon_record_no):
    return query_one(conn, _FIND_COUPON, (coupon_record_no,))


def find_coupon_for_update(conn, coupon_record_no):
    return query_one(conn, _FIND_COUPON + " FOR UPDATE", (coupon_record_no,))


def create_coupon(conn, coupon_record_no, buyer_id, device_id, ip, coupon_code, coupon_name, face_value,
        expire_at, claimed_at):
    return execute_insert(conn, """
        INSERT INTO coupon_records (coupon_record_no, buyer_id, device_id, ip, coupon_code, coupon_name,
        face_value, status, expire_at, claimed_at) VALUES (%s, %s, %s, %s, %s, %s, %s, 'valid', %s, %s)""",
        (coupon_record_no, buyer_id, device_id, ip, coupon_code, coupon_name, face_value, expire_at,
         claimed_at))


def update_coupon_status(conn, coupon_id, new_status):
    return execute(conn, """
        UPDATE coupon_records SET status = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s""",
        (new_status, coupon_id))


_FIND_AFTER_SALE = """SELECT id, after_sale_no, order_id, buyer_id, refund_amount, refund_reason, shipping_address,
    shipping_phone, status, applied_at, updated_at FROM after_sales WHERE after_sale_no = %s"""


def find_after_sale(conn, after_sale_no):
    return query_one(conn, _FIND_AFTER_SALE, (after_sale_no,))


def find_after_sale_for_update(conn, after_sale_no):
    return query_one(conn, _FIND_AFTER_SALE + " FOR UPDATE", (after_sale_no,))


def create_after_sale(conn, after_sale_no, order_id, buyer_id, device_id, ip, refund_amount,
        refund_reason, shipping_address, shipping_phone, applied_at):
    return execute_insert(conn, """
        INSERT INTO after_sales (after_sale_no, order_id, buyer_id, device_id, ip, refund_amount,
        refund_reason, shipping_address, shipping_phone, status, applied_at) VALUES (%s, %s, %s, %s, %s, %s,
        %s, %s, %s, 'pending_process', %s)""",
        (after_sale_no, order_id, buyer_id, device_id, ip, refund_amount, refund_reason, shipping_address,
         shipping_phone, applied_at))


def update_after_sale_status(conn, after_sale_id, new_status):
    return execute(conn, """
        UPDATE after_sales SET status = %s, updated_at = UTC_TIMESTAMP(3) WHERE id = %s""",
        (new_status, after_sale_id))


def cancel_reviewed_order(conn, order_id):
    return execute(conn, """UPDATE orders SET status='cancelled_by_risk',updated_at=UTC_TIMESTAMP(3)
        WHERE id=%s AND status='suspended' AND pay_status='unpaid' AND pre_risk_status='created'""", (order_id,))
