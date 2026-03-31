from flask import Flask, render_template, redirect, jsonify, request, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from wtforms import StringField, SubmitField, PasswordField
from wtforms.validators import DataRequired
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import LoginManager, UserMixin, login_user, current_user, logout_user, login_required
import json
import stripe
import os


app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///store.db'
app.config['SECRET_KEY'] = os.environ.get("APP_SECRET_KEY", "dev-secret")

db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY")

YOUR_DOMAIN = "http://localhost:4242"


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(100), unique=True)
    password = db.Column(db.String(200))
    name = db.Column(db.String(100))
    cart = db.Column(db.Text)
    orders = db.Column(db.Text)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100))
    price = db.Column(db.Integer)
    image = db.Column(db.String(200))


@login_manager.user_loader
def load_user(user_id):
    return db.get_or_404(User, user_id)



class RegisterForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])
    name = StringField("Name", validators=[DataRequired()])
    submit = SubmitField("Sign Up")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Login")



@app.route('/')
def home():
    products = Product.query.all()
    return render_template('index.html', products=products, current_user=current_user)

@app.route('/login', methods=["GET", "POST"])
def login():
    form = LoginForm()

    if form.validate_on_submit():
        user = db.session.execute(
            db.select(User).where(User.email == form.email.data)
        ).scalar()

        if not user:
            flash("Email not found")
            return redirect(url_for("login"))

        if not check_password_hash(user.password, form.password.data):
            flash("Wrong password")
            return redirect(url_for("login"))

        login_user(user)
        return redirect(url_for("home"))

    return render_template("login.html", form=form)


@app.route('/register', methods=["GET", "POST"])
def register():
    form = RegisterForm()

    if form.validate_on_submit():
        existing_user = db.session.execute(
            db.select(User).where(User.email == form.email.data)
        ).scalar()

        if existing_user:
            flash("Email already exists. Login instead.")
            return redirect(url_for('login'))

        hashed_password = generate_password_hash(
            form.password.data,
            method='pbkdf2:sha256',
            salt_length=8
        )

        new_user = User(
            email=form.email.data,
            name=form.name.data,
            password=hashed_password,
            cart="{}"
        )

        db.session.add(new_user)
        db.session.commit()

        login_user(new_user)
        return redirect(url_for('home'))

    return render_template("register.html", form=form)


@app.route("/add-to-cart", methods=["POST"])
@login_required
def add_to_cart():
    product_id = str(request.form.get("product_id"))

    cart = json.loads(current_user.cart) if current_user.cart else {}

    cart[product_id] = cart.get(product_id, 0) + 1

    current_user.cart = json.dumps(cart)
    db.session.commit()

    return redirect(url_for('cart'))


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('home'))


@app.route("/cart")
@login_required
def cart():
    cart = json.loads(current_user.cart) if current_user.cart else {}

    cart_items = []
    total = 0

    for product_id, qty in cart.items():
        product = Product.query.get(int(product_id))

        if product:
            total += product.price * qty
            cart_items.append({
                "id": product_id,
                "name": product.name,
                "price": product.price,
                "image": product.image,
                "quantity": qty
            })

    return render_template("cart.html", cart_items=cart_items, total=total)


@app.route("/remove-from-cart", methods=["POST"])
@login_required
def remove_from_cart():
    product_id = request.form.get("product_id")

    cart = json.loads(current_user.cart) if current_user.cart else {}

    if product_id in cart:
        del cart[product_id]

    current_user.cart = json.dumps(cart)
    db.session.commit()

    return redirect(url_for("cart"))

@app.route('/orders')
@login_required
def orders():
    orders = json.loads(current_user.orders) if current_user.orders else {}

    order_items = []

    for product_id, qty in orders.items():
        product = Product.query.get(int(product_id))

        if product:
            order_items.append({
                "id": product_id,
                "name": product.name,
                "price": product.price,
                "image": product.image,
                "quantity": qty
            })

    return render_template('orders.html', ordered_items=order_items)

@app.route("/add-to-orders", methods=["POST"])
@login_required
def add_to_orders():
    cart = json.loads(current_user.cart) if current_user.cart else {}
    orders = json.loads(current_user.orders) if current_user.orders else {}

    for product_id, qty in cart.items():
        orders[product_id] = orders.get(product_id, 0) + qty

    current_user.orders = json.dumps(orders)

    current_user.cart = "{}"

    db.session.commit()

    return redirect(url_for("orders"))

@app.route("/remove-from-orders", methods=["POST"])
@login_required
def remove_from_orders():
    product_id = request.form.get("product_id")

    orders = json.loads(current_user.orders) if current_user.orders else {}

    if product_id in orders:
        del orders[product_id]

    current_user.orders = json.dumps(orders)
    db.session.commit()

    return redirect(url_for("orders"))

@app.route("/create-checkout-session", methods=["POST"])
def create_checkout_session():
    try:
        product_id = request.form.get("product_id")
        line_items = []

        if product_id:
            product = Product.query.get(int(product_id))
            line_items.append({
                "price_data": {
                    "currency": "inr",
                    "product_data": {"name": product.name},
                    "unit_amount": product.price,
                },
                "quantity": 1,
            })
        else:
            cart = json.loads(current_user.cart) if current_user.cart else {}
            for pid, qty in cart.items():
                product = Product.query.get(int(pid))
                if product:
                    line_items.append({
                        "price_data": {
                            "currency": "inr",
                            "product_data": {"name": product.name},
                            "unit_amount": product.price,
                        },
                        "quantity": qty,
                    })

        checkout_session = stripe.checkout.Session.create(
            line_items=line_items,
            mode="payment",
            success_url=YOUR_DOMAIN + "/success",
            cancel_url=YOUR_DOMAIN + "/cancel",
        )

        return redirect(checkout_session.url, code=303)

    except Exception as e:
        return jsonify(error=str(e)), 400


@app.route("/success")
@login_required
def success():
    cart = json.loads(current_user.cart) if current_user.cart else {}
    orders = json.loads(current_user.orders) if current_user.orders else {}

    # move cart → orders
    for product_id, qty in cart.items():
        orders[product_id] = orders.get(product_id, 0) + qty

    # save
    current_user.orders = json.dumps(orders)

    # clear cart
    current_user.cart = "{}"

    db.session.commit()

    return render_template("success.html")


@app.route("/cancel")
def cancel():
    return render_template("cancel.html")


if __name__ == "__main__":
    app.run(port=4242, debug=True)