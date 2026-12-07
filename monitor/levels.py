from store import fail


def validate_decibels(value):
    if type(value) is not int:
        fail(400, 'invalid_decibels')
    return value


def is_over_limit(db_value, limit_db):
    return validate_decibels(db_value) > limit_db
