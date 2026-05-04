import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

export enum DeliveryStatus {
  ASSIGNED = 'assigned',
  PICKED_UP = 'picked_up',
  EN_ROUTE = 'en_route',
  ARRIVED = 'arrived',
  DELIVERED = 'delivered'
}

interface DeliveryAttributes {
  id: string;
  orderId: string;
  driverId: string;
  status: DeliveryStatus;
  pickedUpAt?: Date;
  deliveredAt?: Date;
  currentLatitude?: number;
  currentLongitude?: number;
  routePolyline?: string;
}

interface DeliveryCreationAttributes extends Optional<DeliveryAttributes, 'id' | 'pickedUpAt' | 'deliveredAt' | 'currentLatitude' | 'currentLongitude' | 'routePolyline'> {}

class Delivery extends Model<DeliveryAttributes, DeliveryCreationAttributes> implements DeliveryAttributes {
  public id!: string;
  public orderId!: string;
  public driverId!: string;
  public status!: DeliveryStatus;
  public pickedUpAt?: Date;
  public deliveredAt?: Date;
  public currentLatitude?: number;
  public currentLongitude?: number;
  public routePolyline?: string;
}

Delivery.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    orderId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'order_id',
      references: {
        model: 'orders',
        key: 'id',
      },
    },
    driverId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'driver_id',
      references: {
        model: 'drivers',
        key: 'id',
      },
    },
    status: {
      type: DataTypes.ENUM(...Object.values(DeliveryStatus)),
      defaultValue: DeliveryStatus.ASSIGNED,
    },
    pickedUpAt: {
      type: DataTypes.DATE,
      allowNull: true,
      field: 'picked_up_at',
    },
    deliveredAt: {
      type: DataTypes.DATE,
      allowNull: true,
      field: 'delivered_at',
    },
    currentLatitude: {
      type: DataTypes.DECIMAL(10, 8),
      allowNull: true,
      field: 'current_latitude',
    },
    currentLongitude: {
      type: DataTypes.DECIMAL(11, 8),
      allowNull: true,
      field: 'current_longitude',
    },
    routePolyline: {
      type: DataTypes.TEXT,
      allowNull: true,
      field: 'route_polyline',
    },
  },
  {
    sequelize,
    modelName: 'Delivery',
    tableName: 'deliveries',
    timestamps: true,
    underscored: true,
  }
);

export default Delivery;
