import User from './User';
import Address from './Address';
import Restaurant from './Restaurant';
import Category from './Category';
import MenuItem from './MenuItem';
import Order from './Order';
import OrderItem from './OrderItem';
import Driver from './Driver';
import Delivery from './Delivery';
import Review from './Review';
import CartItem from './Cart';
import sequelize from '../config/database';

// User - Address associations
User.hasMany(Address, { foreignKey: 'user_id', as: 'addresses' });
Address.belongsTo(User, { foreignKey: 'user_id', as: 'user' });

// Restaurant - Category associations
Restaurant.hasMany(Category, { foreignKey: 'restaurant_id', as: 'categories' });
Category.belongsTo(Restaurant, { foreignKey: 'restaurant_id', as: 'restaurant' });

// Category - MenuItem associations
Category.hasMany(MenuItem, { foreignKey: 'category_id', as: 'menuItems' });
MenuItem.belongsTo(Category, { foreignKey: 'category_id', as: 'category' });

// Restaurant - MenuItem through Category
Restaurant.hasMany(MenuItem, { 
  through: 'categories',
  source: 'id',
  foreignKey: 'restaurant_id',
  as: 'menuItems'
});

// User - Order associations
User.hasMany(Order, { foreignKey: 'user_id', as: 'orders' });
Order.belongsTo(User, { foreignKey: 'user_id', as: 'user' });

// Restaurant - Order associations
Restaurant.hasMany(Order, { foreignKey: 'restaurant_id', as: 'orders' });
Order.belongsTo(Restaurant, { foreignKey: 'restaurant_id', as: 'restaurant' });

// Order - OrderItem associations
Order.hasMany(OrderItem, { foreignKey: 'order_id', as: 'orderItems' });
OrderItem.belongsTo(Order, { foreignKey: 'order_id', as: 'order' });

// MenuItem - OrderItem associations
MenuItem.hasMany(OrderItem, { foreignKey: 'menu_item_id', as: 'orderItems' });
OrderItem.belongsTo(MenuItem, { foreignKey: 'menu_item_id', as: 'menuItem' });

// Order - Delivery associations
Order.hasOne(Delivery, { foreignKey: 'order_id', as: 'delivery' });
Delivery.belongsTo(Order, { foreignKey: 'order_id', as: 'order' });

// Driver - Delivery associations
Driver.hasMany(Delivery, { foreignKey: 'driver_id', as: 'deliveries' });
Delivery.belongsTo(Driver, { foreignKey: 'driver_id', as: 'driver' });

// User - Review associations
User.hasMany(Review, { foreignKey: 'user_id', as: 'reviews' });
Review.belongsTo(User, { foreignKey: 'user_id', as: 'user' });

// Restaurant - Review associations
Restaurant.hasMany(Review, { foreignKey: 'restaurant_id', as: 'reviews' });
Review.belongsTo(Restaurant, { foreignKey: 'restaurant_id', as: 'restaurant' });

// Order - Review associations
Order.hasOne(Review, { foreignKey: 'order_id', as: 'review' });
Review.belongsTo(Order, { foreignKey: 'order_id', as: 'order' });

// User - CartItem associations
User.hasMany(CartItem, { foreignKey: 'user_id', as: 'cartItems' });
CartItem.belongsTo(User, { foreignKey: 'user_id', as: 'user' });

// Restaurant - CartItem associations
Restaurant.hasMany(CartItem, { foreignKey: 'restaurant_id', as: 'cartItems' });
CartItem.belongsTo(Restaurant, { foreignKey: 'restaurant_id', as: 'restaurant' });

// MenuItem - CartItem associations
MenuItem.hasMany(CartItem, { foreignKey: 'menu_item_id', as: 'cartItems' });
CartItem.belongsTo(MenuItem, { foreignKey: 'menu_item_id', as: 'menuItem' });

// User - Driver (for driver users)
User.hasOne(Driver, { foreignKey: 'user_id', as: 'driver' });
Driver.belongsTo(User, { foreignKey: 'user_id', as: 'user' });

export {
  User,
  Address,
  Restaurant,
  Category,
  MenuItem,
  Order,
  OrderItem,
  Driver,
  Delivery,
  Review,
  CartItem,
  sequelize
};
