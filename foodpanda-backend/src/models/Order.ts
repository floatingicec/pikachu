import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

export enum OrderStatus {
  PENDING = 'pending',
  CONFIRMED = 'confirmed',
  PREPARING = 'preparing',
  READY = 'ready',
  DELIVERING = 'delivering',
  DELIVERED = 'delivered',
  CANCELLED = 'cancelled'
}

export enum PaymentMethod {
  CASH = 'cash',
  CARD = 'card',
  WALLET = 'wallet'
}

export enum PaymentStatus {
  PENDING = 'pending',
  PAID = 'paid',
  FAILED = 'failed',
  REFUNDED = 'refunded'
}

interface OrderAttributes {
  id: string;
  orderNumber: string;
  userId: string;
  restaurantId: string;
  status: OrderStatus;
  subtotal: number;
  deliveryFee: number;
  serviceFee: number;
  discount: number;
  total: number;
  deliveryAddressId?: string;
  deliveryAddress?: string;
  deliveryNotes?: string;
  paymentMethod: PaymentMethod;
  paymentStatus: PaymentStatus;
  paymentId?: string;
  estimatedDeliveryTime?: Date;
  placedAt?: Date;
  confirmedAt?: Date;
  deliveredAt?: Date;
}

interface OrderCreationAttributes extends Optional<OrderAttributes, 'id' | 'deliveryAddressId' | 'deliveryNotes' | 'paymentId' | 'estimatedDeliveryTime' | 'confirmedAt' | 'deliveredAt'> {}

class Order extends Model<OrderAttributes, OrderCreationAttributes> implements OrderAttributes {
  public id!: string;
  public orderNumber!: string;
  public userId!: string;
  public restaurantId!: string;
  public status!: OrderStatus;
  public subtotal!: number;
  public deliveryFee!: number;
  public serviceFee!: number;
  public discount!: number;
  public total!: number;
  public deliveryAddressId?: string;
  public deliveryAddress?: string;
  public deliveryNotes?: string;
  public paymentMethod!: PaymentMethod;
  public paymentStatus!: PaymentStatus;
  public paymentId?: string;
  public estimatedDeliveryTime?: Date;
  public placedAt?: Date;
  public confirmedAt?: Date;
  public deliveredAt?: Date;
}

Order.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    orderNumber: {
      type: DataTypes.STRING(20),
      allowNull: false,
      unique: true,
      field: 'order_number',
    },
    userId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'user_id',
      references: {
        model: 'users',
        key: 'id',
      },
    },
    restaurantId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'restaurant_id',
      references: {
        model: 'restaurants',
        key: 'id',
      },
    },
    status: {
      type: DataTypes.ENUM(...Object.values(OrderStatus)),
      defaultValue: OrderStatus.PENDING,
    },
    subtotal: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
    },
    deliveryFee: {
      type: DataTypes.DECIMAL(10, 2),
      defaultValue: 0,
      field: 'delivery_fee',
    },
    serviceFee: {
      type: DataTypes.DECIMAL(10, 2),
      defaultValue: 0,
      field: 'service_fee',
    },
    discount: {
      type: DataTypes.DECIMAL(10, 2),
      defaultValue: 0,
    },
    total: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
    },
    deliveryAddressId: {
      type: DataTypes.UUID,
      allowNull: true,
      field: 'delivery_address_id',
    },
    deliveryAddress: {
      type: DataTypes.STRING(500),
      allowNull: true,
      field: 'delivery_address',
    },
    deliveryNotes: {
      type: DataTypes.TEXT,
      allowNull: true,
      field: 'delivery_notes',
    },
    paymentMethod: {
      type: DataTypes.ENUM(...Object.values(PaymentMethod)),
      defaultValue: PaymentMethod.CASH,
      field: 'payment_method',
    },
    paymentStatus: {
      type: DataTypes.ENUM(...Object.values(PaymentStatus)),
      defaultValue: PaymentStatus.PENDING,
      field: 'payment_status',
    },
    paymentId: {
      type: DataTypes.STRING(255),
      allowNull: true,
      field: 'payment_id',
    },
    estimatedDeliveryTime: {
      type: DataTypes.DATE,
      allowNull: true,
      field: 'estimated_delivery_time',
    },
    placedAt: {
      type: DataTypes.DATE,
      allowNull: true,
      field: 'placed_at',
    },
    confirmedAt: {
      type: DataTypes.DATE,
      allowNull: true,
      field: 'confirmed_at',
    },
    deliveredAt: {
      type: DataTypes.DATE,
      allowNull: true,
      field: 'delivered_at',
    },
  },
  {
    sequelize,
    modelName: 'Order',
    tableName: 'orders',
    timestamps: true,
    underscored: true,
  }
);

export default Order;
